//! The files takes are recorded in: 16-bit mono WAV, whole at any moment, even if the phone dies.

use std::{fs::{File, OpenOptions}, io::{Read, Seek, SeekFrom, Write}, sync::Mutex};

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
        file.write_all(&header(rate, 0))?;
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

/// A recording's samples, and how many there are in a second.
pub fn samples(path: &str) -> Result<(Vec<f32>, usize), Failed> {
    let bytes = std::fs::read(path)?;
    let rate = bytes.get(24..28).map_or(0, |rate| u32::from_le_bytes([rate[0], rate[1], rate[2], rate[3]]));
    let samples = bytes.get(HEADER as usize..).unwrap_or_default().chunks_exact(2).map(|b| f32::from(i16::from_le_bytes([b[0], b[1]])) / 32768.0).collect();
    Ok((samples, rate.max(1) as usize))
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
    let mut rate = [0; 4];
    file.seek(SeekFrom::Start(24))?;
    file.read_exact(&mut rate)?;
    let rate = u32::from_le_bytes(rate);
    let bytes = (file.seek(SeekFrom::End(0))?.saturating_sub(HEADER) & !1) as u32;
    file.seek(SeekFrom::Start(0))?;
    file.write_all(&header(rate, bytes))?;
    Ok(f64::from(bytes) / 2.0 / f64::from(rate))
}

fn header(rate: u32, bytes: u32) -> Vec<u8> {
    [b"RIFF".as_slice(), &(bytes + 36).to_le_bytes(), b"WAVEfmt ", &16u32.to_le_bytes(), &1u16.to_le_bytes(), &1u16.to_le_bytes(),
     &rate.to_le_bytes(), &(rate * 2).to_le_bytes(), &2u16.to_le_bytes(), &16u16.to_le_bytes(), b"data", &bytes.to_le_bytes()].concat()
}
