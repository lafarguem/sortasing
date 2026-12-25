plugins { id("com.android.application") }

android {
    namespace = "io.github.lafarguem.zong.bench"
    compileSdk = 36
    buildToolsVersion = "36.0.0"
    ndkVersion = "28.2.13676358"
    defaultConfig {
        applicationId = "io.github.lafarguem.zong.bench"
        minSdk = 31
        targetSdk = 36
        ndk { abiFilters += "arm64-v8a" }
        externalNativeBuild {
            // -PwhisperDir=…: a checkout of whisper.cpp
            cmake { arguments += listOf("-DWHISPER_DIR=${providers.gradleProperty("whisperDir").get()}", "-DCMAKE_BUILD_TYPE=Release", "-DANDROID_STL=c++_shared") }
        }
    }
    externalNativeBuild { cmake { path = file("src/main/cpp/CMakeLists.txt"); version = "3.31.6" } }
    buildTypes { release { signingConfig = signingConfigs.getByName("debug"); isMinifyEnabled = false } }
}

dependencies { implementation("com.microsoft.onnxruntime:onnxruntime-android:1.32.0") }
