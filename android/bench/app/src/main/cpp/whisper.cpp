#include <jni.h>
#include <chrono>
#include <string>
#include <vector>
#include "whisper.h"

static double now() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

// "seconds to load|seconds to transcribe|what was heard", or "" if it failed.
extern "C" JNIEXPORT jstring JNICALL
Java_io_github_lafarguem_zong_bench_Whisper_transcribe(JNIEnv *env, jobject, jstring model, jfloatArray audio, jint threads) {
    const char *path = env->GetStringUTFChars(model, nullptr);
    double began = now();
    whisper_context_params with = whisper_context_default_params();
    with.use_gpu = false;
    whisper_context *context = whisper_init_from_file_with_params(path, with);
    env->ReleaseStringUTFChars(model, path);
    if (!context) return env->NewStringUTF("");
    double loaded = now();
    std::vector<float> samples(env->GetArrayLength(audio));
    env->GetFloatArrayRegion(audio, 0, (jsize) samples.size(), samples.data());
    whisper_full_params params = whisper_full_default_params(WHISPER_SAMPLING_GREEDY);
    params.n_threads = threads;
    params.language = "en";
    params.no_context = true;
    params.token_timestamps = true;
    params.print_progress = params.print_realtime = params.print_timestamps = false;
    std::string said;
    if (whisper_full(context, params, samples.data(), (int) samples.size()) == 0) {
        said = std::to_string(loaded - began) + "|" + std::to_string(now() - loaded) + "|";
        for (int i = 0; i < whisper_full_n_segments(context); i++) said += whisper_full_get_segment_text(context, i);
    }
    whisper_free(context);
    // As bytes: NewStringUTF wants Java's own kind of UTF-8.
    jbyteArray bytes = env->NewByteArray((jsize) said.size());
    env->SetByteArrayRegion(bytes, 0, (jsize) said.size(), (const jbyte *) said.data());
    jclass string = env->FindClass("java/lang/String");
    return (jstring) env->NewObject(string, env->GetMethodID(string, "<init>", "([BLjava/lang/String;)V"), bytes, env->NewStringUTF("UTF-8"));
}
