// The words sung in a voice, by Whisper, and when each is over. The core makes lines of them (lyrics.rs, which says how they're written).
#include <string>
#include "whisper.h"

// `going` is shared with who asked: its first byte isn't 0 once it's to stop, and the second is how much is done, out of 100.
static std::string hear(whisper_context *whisper, const float *samples, int count, int threads, volatile char *going) {
    whisper_full_params how = whisper_full_default_params(WHISPER_SAMPLING_GREEDY);
    how.n_threads = threads;
    how.language = "auto";
    how.no_context = true;  // stops one misheard line from snowballing
    how.print_progress = how.print_realtime = how.print_timestamps = false;
    how.abort_callback = [](void *going) { return *static_cast<volatile char *>(going) != 0; };
    how.progress_callback = [](whisper_context *, whisper_state *, int done, void *going) { static_cast<volatile char *>(going)[1] = (char) done; };
    how.abort_callback_user_data = how.progress_callback_user_data = const_cast<char *>(going);
    std::string said;
    if (whisper_full(whisper, how, samples, count) != 0) return said;
    for (int line = 0; line < whisper_full_n_segments(whisper); line++) {
        said += '\x1e' + std::to_string(whisper_full_get_segment_t0(whisper, line)) + ' ' + std::to_string(whisper_full_get_segment_t1(whisper, line));
        for (int i = 0; i < whisper_full_n_tokens(whisper, line); i++) {
            auto piece = whisper_full_get_token_data(whisper, line, i);
            if (piece.id < whisper_token_eot(whisper))
                said += '\x1f' + std::to_string(piece.t_dtw) + ' ' + whisper_token_to_str(whisper, piece.id);
        }
    }
    return said;
}

static whisper_context *load(const char *model) {
    whisper_context_params how = whisper_context_default_params();
    how.use_gpu = false;
    how.flash_attn = false;  // or it doesn't tell when words are sung
    how.dtw_token_timestamps = true;
    how.dtw_aheads_preset = WHISPER_AHEADS_LARGE_V3_TURBO;
    return whisper_init_from_file_with_params(model, how);
}

#ifdef __ANDROID__
#include <jni.h>

extern "C" JNIEXPORT jbyteArray JNICALL Java_io_github_lafarguem_zong_sound_Whisper_hear(
        JNIEnv *env, jobject, jstring model, jobject voice, jint threads, jobject going) {
    const char *path = env->GetStringUTFChars(model, nullptr);
    whisper_context *whisper = load(path);
    env->ReleaseStringUTFChars(model, path);
    if (!whisper) return nullptr;
    auto samples = static_cast<const float *>(env->GetDirectBufferAddress(voice));
    std::string said = hear(whisper, samples, (int) (env->GetDirectBufferCapacity(voice) / sizeof(float)), threads, static_cast<char *>(env->GetDirectBufferAddress(going)));
    whisper_free(whisper);
    jbyteArray bytes = env->NewByteArray((jsize) said.size());
    env->SetByteArrayRegion(bytes, 0, (jsize) said.size(), (const jbyte *) said.data());
    return bytes;
}
#endif
