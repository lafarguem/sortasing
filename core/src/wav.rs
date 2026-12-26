//! The files takes are recorded in: 16-bit mono WAV, whole at any moment, even if the phone dies. And those recordings are decoded to.

use std::{
    fs::{File, OpenOptions},
    io::{Read, Seek, SeekFrom, Write},
    sync::Mutex,
};

const HEADER: u64 = 44;

#[derive(Debug, thiserror::Error, uniffi::Error)]
#[uniffi(flat_error)]
pub enum Failed {
    #[error("{0}")]
    File(#[from] std::io::Error),
}

#[derive(uniffi::Object)]
pub struct Wav {
    file: Mutex<File>,
}

#[uniffi::export]
impl Wav {
    #[uniffi::constructor]
    pub fn create(path: &str, rate: u32) -> Result<Self, Failed> {
        let mut file = OpenOptions::new().read(true).write(true).create_new(true).open(path)?;
        file.write_all(&header(rate, 1, 0))?;
        Ok(Self { file: Mutex::new(file) })
    }

    pub fn write(&self, samples: &[f32]) -> Result<(), Failed> {
        let bytes: Vec<u8> = samples.iter().flat_map(|x| ((x.clamp(-1.0, 1.0) * 32767.0) as i16).to_le_bytes()).collect();
        Ok(self.file.lock().unwrap().write_all(&bytes)?)
    }

    pub fn finish(&self) -> Result<(), Failed> {
        let mut file = self.file.lock().unwrap();
        lengthen(&mut file)?;
        Ok(file.sync_all()?)
    }
}

/// Makes a file whose recording was cut short whole: how long it is (s).
#[uniffi::export]
pub fn mend(path: &str) -> Result<f64, Failed> {
    lengthen(&mut OpenOptions::new().read(true).write(true).open(path)?)
}

/// Makes a file of 16-bit samples, `channels` at a time, a WAV: 44 bytes are left for that before them.
#[uniffi::export]
pub fn head(path: &str, rate: u32, channels: u32) -> Result<(), Failed> {
    let mut file = OpenOptions::new().write(true).open(path)?;
    let bytes = file.metadata()?.len().saturating_sub(HEADER) as u32;
    Ok(file.write_all(&header(rate, channels as u16, bytes))?)
}

/// A recording's samples, those of each side, and how many there are in a second.
pub fn sides(path: &str) -> Result<(Vec<Vec<f32>>, usize), Failed> {
    let bytes = std::fs::read(path)?;
    let (channels, rate) = bytes.get(22..28).map_or((1, 1), |b| (u16::from_le_bytes([b[0], b[1]]), u32::from_le_bytes([b[2], b[3], b[4], b[5]])));
    let (channels, samples) = (usize::from(channels.max(1)), bytes.get(HEADER as usize..).unwrap_or_default());
    let side =
        |side: usize| samples.chunks_exact(2 * channels).map(|frame| f32::from(i16::from_le_bytes([frame[2 * side], frame[2 * side + 1]])) / 32768.0).collect();
    Ok(((0..channels.min(2)).map(side).collect(), rate.max(1) as usize))
}

/// The same, both sides together.
pub fn samples(path: &str) -> Result<(Vec<f32>, usize), Failed> {
    let (sides, rate) = sides(path)?;
    Ok((mixed(sides), rate))
}

pub fn mixed(mut sides: Vec<Vec<f32>>) -> Vec<f32> {
    match sides.pop() {
        Some(last) if !sides.is_empty() => sides[0].iter().zip(&last).map(|(a, b)| (a + b) / 2.0).collect(),
        one => one.unwrap_or_default(),
    }
}

/// How loud a recording is through its length, in `parts` (each from 0 to 1), to draw it.
#[uniffi::export]
pub fn outline(path: &str, parts: u32) -> Result<Vec<f32>, Failed> {
    let (samples, _) = samples(path)?;
    let long = samples.len().div_ceil(parts.max(1) as usize).max(1);
    let loud: Vec<f32> = samples.chunks(long).map(crate::sound::rms).collect();
    let most = loud.iter().copied().fold(1e-4, f32::max);
    Ok(loud.iter().map(|x| x / most).collect())
}

/// Writes how long the recording has become in its header.
fn lengthen(file: &mut File) -> Result<f64, Failed> {
    let mut kind = [0; 6];
    file.seek(SeekFrom::Start(22))?;
    file.read_exact(&mut kind)?;
    let (channels, rate) = (u16::from_le_bytes([kind[0], kind[1]]).max(1), u32::from_le_bytes([kind[2], kind[3], kind[4], kind[5]]));
    let bytes = (file.seek(SeekFrom::End(0))?.saturating_sub(HEADER) & !1) as u32;
    file.seek(SeekFrom::Start(0))?;
    file.write_all(&header(rate, channels, bytes))?;
    Ok(f64::from(bytes) / f64::from(2 * channels) / f64::from(rate))
}

fn header(rate: u32, channels: u16, bytes: u32) -> Vec<u8> {
    let frame = 2 * channels;
    [
        b"RIFF".as_slice(),
        &(bytes + 36).to_le_bytes(),
        b"WAVEfmt ",
        &16u32.to_le_bytes(),
        &1u16.to_le_bytes(),
        &channels.to_le_bytes(),
        &rate.to_le_bytes(),
        &(rate * u32::from(frame)).to_le_bytes(),
        &frame.to_le_bytes(),
        &16u16.to_le_bytes(),
        b"data",
        &bytes.to_le_bytes(),
    ]
    .concat()
}
