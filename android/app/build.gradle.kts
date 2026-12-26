plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
}

val ndk = "28.2.13676358"
val onMac = System.getProperty("os.name").startsWith("Mac")  // it's built on Linux too (checks.yml)

android {
    namespace = "io.github.lafarguem.zong"
    compileSdk { version = release(37) { minorApiLevel = 2 } }
    ndkVersion = ndk
    defaultConfig {
        applicationId = "io.github.lafarguem.zong"
        minSdk = 35
        targetSdk = 36
        versionCode = 1
        versionName = "0.1.0"
        ndk { abiFilters += "arm64-v8a" }
        externalNativeBuild { cmake { arguments += listOf("-DCMAKE_BUILD_TYPE=Release", "-DANDROID_STL=c++_static") } }  // in a debug build too: it would take forever
    }
    externalNativeBuild { cmake { path = file("src/main/cpp/CMakeLists.txt"); version = "3.31.6" } }
    buildFeatures { compose = true }
    packaging { jniLibs {  // yt-dlp's Python is run from its file
        useLegacyPackaging = true
        keepDebugSymbols += "**/libpython.zip.so"  // it isn't a library
    } }
    testOptions { unitTests {
        isReturnDefaultValues = true  // Android's log says nothing
        all { it.systemProperty("jna.library.path", rootProject.file("../core/target/release").path) }  // the core, built for this computer
    } }
    buildTypes {
        release { signingConfig = signingConfigs.getByName("debug") }  // it's only ever installed from this Mac
        debug { applicationIdSuffix = ".test" }  // beside the real one, with a library of its own
    }
}

// The Rust core: its library, then the Kotlin that calls it.
abstract class Core : DefaultTask() {
    @get:InputFiles @get:PathSensitive(PathSensitivity.RELATIVE) abstract val sources: ConfigurableFileCollection
    @get:Internal abstract val crate: DirectoryProperty
    @get:Input abstract val linker: Property<String>
    @get:Input abstract val cargo: Property<String>
    @get:Input abstract val built: Property<String>  // what the core is called, built for this computer
    @get:OutputDirectory abstract val libraries: DirectoryProperty
    @get:OutputDirectory abstract val kotlin: DirectoryProperty
    @get:Inject abstract val run: ExecOperations
    @get:Inject abstract val files: FileSystemOperations

    @TaskAction fun build() {
        val folder = crate.get().asFile
        fun cargo(vararg asked: String) = run.exec {
            workingDir = folder
            environment("CARGO_TARGET_AARCH64_LINUX_ANDROID_LINKER", linker.get())
            environment("RUSTFLAGS", "")
            if (built.get().endsWith(".so") && "--target" !in asked)  // on Linux, stripping it takes the names the bindings are read from
                environment("CARGO_PROFILE_RELEASE_STRIP", "false")
            commandLine(cargo.get(), *asked)
        }
        cargo("build", "--release", "--lib", "--target", "aarch64-linux-android", "--quiet")
        cargo("build", "--release", "--lib", "--quiet")  // for this computer, with the names the bindings are read from
        cargo("run", "--release", "--quiet", "--bin", "uniffi-bindgen", "generate", "--library", "target/release/${built.get()}",
            "--language", "kotlin", "--no-format", "--out-dir", kotlin.get().asFile.path)
        files.sync {
            from(File(folder, "target/aarch64-linux-android/release/libzong_core.so"))
            into(libraries.dir("arm64-v8a"))
        }
    }
}

androidComponents {
    val core = tasks.register<Core>("core") {
        crate = rootProject.layout.projectDirectory.dir("../core")
        sources.from(rootProject.fileTree("../core") { include("src/**", "Cargo.*", "build.rs") })
        linker = sdkComponents.ndkDirectory.map { "$it/toolchains/llvm/prebuilt/${if (onMac) "darwin" else "linux"}-x86_64/bin/aarch64-linux-android33-clang" }
        built = if (onMac) "libzong_core.dylib" else "libzong_core.so"
        cargo = providers.environmentVariable("CARGO").orElse("${System.getProperty("user.home")}/.cargo/bin/cargo")
    }
    onVariants { variant ->
        variant.sources.jniLibs?.addGeneratedSourceDirectory(core, Core::libraries)
        variant.sources.kotlin?.addGeneratedSourceDirectory(core, Core::kotlin)
    }
}

dependencies {
    implementation(platform("androidx.compose:compose-bom:2026.12.00"))
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.activity:activity-compose:1.13.1")
    implementation("androidx.camera:camera-camera2:1.7.0")  // to scan the Mac's code
    implementation("androidx.camera:camera-lifecycle:1.7.0")
    implementation("androidx.camera:camera-compose:1.7.0")
    implementation("com.google.zxing:core:3.6.0")
    implementation("com.microsoft.onnxruntime:onnxruntime-android:1.32.0")  // runs the neural networks
    implementation("io.github.junkfood02.youtubedl-android:library:0.18.1")  // yt-dlp, which gets originals from YouTube
    implementation("net.java.dev.jna:jna:5.19.1@aar")  // what the Rust core is called through
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20250517")  // Android's is only there on a phone
    testImplementation("net.java.dev.jna:jna:5.19.1")
}
