//! Writes the Kotlin that calls this library (run by app/build.gradle.kts).
fn main() {
    uniffi::uniffi_bindgen_main()
}
