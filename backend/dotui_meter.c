/*
 * Native PipeWire audio meter for DotUI (20-band log FFT, stereo VU, 4-bar mini-EQ).
 *
 * Connects directly to Soloist's PipeWire stream node (default "spotify") with
 * node.passive=true so it never keeps audio hardware awake. Runs a self-contained
 * 1024-point radix-2 FFT + stereo RMS/peak tracker in C with minimal CPU & RAM.
 */

#define _POSIX_C_SOURCE 200809L

#include <math.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include <pipewire/pipewire.h>
#include <spa/param/audio/format-utils.h>
#include <spa/param/props.h>

#define FFT_N 1024
#define NUM_BARS 20
#define SAMPLE_RATE 44100
#define DB_FLOOR (-54.0f)
#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

typedef struct {
  int lo_bin;
  int hi_bin;
  float tilt;
} BandRange;

typedef struct {
  struct pw_main_loop *loop;
  struct pw_stream *stream;
  struct spa_hook stream_listener;

  int fps;
  bool mini_only;
  int sample_rate;
  int frames_per_emit;

  /* Precomputed DSP tables */
  float hann[FFT_N];
  BandRange bands[NUM_BARS];

  /* Ring buffer for latest FFT_N mono samples */
  float mono_ring[FFT_N];
  int ring_pos;

  /* Per-emit-window accumulators */
  int accum_frames;
  double sum_l;
  double sum_r;
  float max_l;
  float max_r;

  /* Smoothed meter state */
  float bars[NUM_BARS];
  float peaks[NUM_BARS];
  float last_mini[4];
  bool have_emitted_mini;
  float vu_l;
  float vu_r;
  float vu_peak_l;
  float vu_peak_r;
} MeterApp;

static float amp_to_norm(float amp) {
  if (amp <= 1e-6f) return 0.0f;
  float db = 20.0f * log10f(amp);
  float norm = (db - DB_FLOOR) / (-DB_FLOOR);
  if (norm < 0.0f) return 0.0f;
  if (norm > 1.0f) return 1.0f;
  return norm;
}

static void init_dsp_tables(MeterApp *app, int rate) {
  app->sample_rate = rate > 0 ? rate : SAMPLE_RATE;
  app->frames_per_emit = app->sample_rate / (app->fps > 0 ? app->fps : 12);
  if (app->frames_per_emit < 256) app->frames_per_emit = 256;

  for (int i = 0; i < FFT_N; i++) {
    app->hann[i] = 0.5f * (1.0f - cosf((float)(2.0 * M_PI * i) / (float)(FFT_N - 1)));
  }

  const double f_min = 45.0;
  const double f_max = 16000.0;
  const double bin_hz = (double)app->sample_rate / (double)FFT_N;
  const int max_bin = FFT_N / 2;

  for (int i = 0; i < NUM_BARS; i++) {
    double lo_hz = f_min * pow(f_max / f_min, (double)i / (double)NUM_BARS);
    double hi_hz = f_min * pow(f_max / f_min, (double)(i + 1) / (double)NUM_BARS);
    int lo = (int)floor(lo_hz / bin_hz);
    int hi = (int)ceil(hi_hz / bin_hz);
    if (lo < 1) lo = 1;
    if (lo > max_bin) lo = max_bin;
    if (hi <= lo) hi = lo + 1;
    if (hi > max_bin + 1) hi = max_bin + 1;
    app->bands[i].lo_bin = lo;
    app->bands[i].hi_bin = hi;
    app->bands[i].tilt = 1.0f + ((float)i / (float)(NUM_BARS - 1)) * 1.4f;
  }
}

/* In-place radix-2 Cooley-Tukey FFT on FFT_N complex samples. */
static void fft_radix2(float *re, float *im) {
  int j = 0;
  for (int i = 1; i < FFT_N; i++) {
    int bit = FFT_N >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      float tr = re[i]; re[i] = re[j]; re[j] = tr;
      float ti = im[i]; im[i] = im[j]; im[j] = ti;
    }
  }

  for (int len = 2; len <= FFT_N; len <<= 1) {
    float ang = (float)(-2.0 * M_PI / (double)len);
    float wlen_r = cosf(ang);
    float wlen_i = sinf(ang);
    int half = len >> 1;
    for (int i = 0; i < FFT_N; i += len) {
      float wr = 1.0f;
      float wi = 0.0f;
      for (int k = 0; k < half; k++) {
        int u = i + k;
        int v = u + half;
        float vr = re[v] * wr - im[v] * wi;
        float vi = re[v] * wi + im[v] * wr;
        re[v] = re[u] - vr;
        im[v] = im[u] - vi;
        re[u] += vr;
        im[u] += vi;
        float next_wr = wr * wlen_r - wi * wlen_i;
        wi = wr * wlen_i + wi * wlen_r;
        wr = next_wr;
      }
    }
  }
}

static void emit_frame(MeterApp *app) {
  float dt = 1.0f / (float)(app->fps > 0 ? app->fps : 12);
  int n = app->accum_frames > 0 ? app->accum_frames : 1;

  float rms_l = sqrtf((float)(app->sum_l / (double)n));
  float rms_r = sqrtf((float)(app->sum_r / (double)n));
  float vu_l_raw = amp_to_norm(rms_l);
  float vu_r_raw = amp_to_norm(rms_r);
  bool clip_l = app->max_l >= 0.98f;
  bool clip_r = app->max_r >= 0.98f;

  float vu_decay = fmaxf(0.01f, dt * 2.4f);
  float vu_peak_decay = fmaxf(0.005f, dt * 0.6f);
  app->vu_l = (vu_l_raw < app->vu_l) ? fmaxf(vu_l_raw, app->vu_l - vu_decay) : (0.35f * app->vu_l + 0.65f * vu_l_raw);
  app->vu_r = (vu_r_raw < app->vu_r) ? fmaxf(vu_r_raw, app->vu_r - vu_decay) : (0.35f * app->vu_r + 0.65f * vu_r_raw);
  app->vu_peak_l = fmaxf(app->vu_l, app->vu_peak_l - vu_peak_decay);
  app->vu_peak_r = fmaxf(app->vu_r, app->vu_peak_r - vu_peak_decay);

  float re[FFT_N];
  float im[FFT_N];
  int pos = app->ring_pos;
  for (int i = 0; i < FFT_N; i++) {
    re[i] = app->mono_ring[(pos + i) & (FFT_N - 1)] * app->hann[i];
    im[i] = 0.0f;
  }
  fft_radix2(re, im);

  float scale = 1.0f / (float)(FFT_N / 2);
  float bar_decay = fmaxf(0.01f, dt * 3.0f);
  float peak_decay = fmaxf(0.005f, dt * 0.75f);

  for (int b = 0; b < NUM_BARS; b++) {
    int lo = app->bands[b].lo_bin;
    int hi = app->bands[b].hi_bin;
    double acc = 0.0;
    int cnt = 0;
    for (int k = lo; k < hi && k <= FFT_N / 2; k++) {
      float mag = hypotf(re[k], im[k]) * scale;
      acc += (double)(mag * mag);
      cnt++;
    }
    float mag = cnt > 0 ? sqrtf((float)(acc / (double)cnt)) : 0.0f;
    float target = amp_to_norm(mag * app->bands[b].tilt * 2.2f);
    float cur = app->bars[b];
    if (target >= cur) cur = 0.4f * cur + 0.6f * target;
    else cur = fmaxf(target, cur - bar_decay);
    if (cur < 0.0f) cur = 0.0f;
    if (cur > 1.0f) cur = 1.0f;
    app->bars[b] = cur;
    app->peaks[b] = fmaxf(cur, app->peaks[b] - peak_decay);
  }

  float mini[4];
  for (int g = 0; g < 4; g++) {
    float mx = 0.0f;
    for (int j = 0; j < 5; j++) {
      float v = app->bars[g * 5 + j];
      if (v > mx) mx = v;
    }
    mini[g] = mx;
  }

  /* Reset window accumulators */
  app->accum_frames = 0;
  app->sum_l = 0.0;
  app->sum_r = 0.0;
  app->max_l = 0.0f;
  app->max_r = 0.0f;

  if (app->mini_only) {
    bool changed = !app->have_emitted_mini;
    for (int g = 0; g < 4 && !changed; g++) {
      if (fabsf(mini[g] - app->last_mini[g]) >= 0.015f) changed = true;
    }
    if (!changed) return;
    for (int g = 0; g < 4; g++) app->last_mini[g] = mini[g];
    app->have_emitted_mini = true;
    printf("{\"event\":\"audio_meter\",\"data\":{\"mini\":[%.3f,%.3f,%.3f,%.3f]}}\n",
           mini[0], mini[1], mini[2], mini[3]);
    fflush(stdout);
    return;
  }

  printf("{\"event\":\"audio_meter\",\"data\":{\"bars\":[");
  for (int i = 0; i < NUM_BARS; i++) printf("%s%.3f", i ? "," : "", app->bars[i]);
  printf("],\"peaks\":[");
  for (int i = 0; i < NUM_BARS; i++) printf("%s%.3f", i ? "," : "", app->peaks[i]);
  printf("],\"mini\":[%.3f,%.3f,%.3f,%.3f],\"vuL\":%.3f,\"vuR\":%.3f,\"vuPeakL\":%.3f,\"vuPeakR\":%.3f,\"clipL\":%s,\"clipR\":%s}}\n",
         mini[0], mini[1], mini[2], mini[3],
         app->vu_l, app->vu_r, app->vu_peak_l, app->vu_peak_r,
         clip_l ? "true" : "false", clip_r ? "true" : "false");
  fflush(stdout);
}

static void feed_stereo_f32(MeterApp *app, const float *samples, int n_frames) {
  for (int i = 0; i < n_frames; i++) {
    float l = samples[i * 2];
    float r = samples[i * 2 + 1];
    app->sum_l += (double)l * (double)l;
    app->sum_r += (double)r * (double)r;
    float al = fabsf(l);
    float ar = fabsf(r);
    if (al > app->max_l) app->max_l = al;
    if (ar > app->max_r) app->max_r = ar;

    app->mono_ring[app->ring_pos] = 0.5f * (l + r);
    app->ring_pos = (app->ring_pos + 1) & (FFT_N - 1);
    app->accum_frames++;

    if (app->accum_frames >= app->frames_per_emit) {
      emit_frame(app);
    }
  }
}

static void on_process(void *userdata) {
  MeterApp *app = (MeterApp *)userdata;
  struct pw_buffer *b = pw_stream_dequeue_buffer(app->stream);
  if (!b) return;

  struct spa_buffer *buf = b->buffer;
  float *samples = (float *)buf->datas[0].data;
  if (samples && buf->datas[0].chunk) {
    uint32_t size = buf->datas[0].chunk->size;
    int n_frames = (int)(size / (sizeof(float) * 2));
    if (n_frames > 0) feed_stereo_f32(app, samples, n_frames);
  }
  pw_stream_queue_buffer(app->stream, b);
}

static void on_param_changed(void *userdata, uint32_t id, const struct spa_pod *param) {
  MeterApp *app = (MeterApp *)userdata;
  if (!param || id != SPA_PARAM_Format) return;

  struct spa_audio_info_raw info;
  memset(&info, 0, sizeof(info));
  if (spa_format_audio_raw_parse(param, &info) < 0) return;

  int rate = info.rate > 0 ? (int)info.rate : SAMPLE_RATE;
  if (rate != app->sample_rate) {
    init_dsp_tables(app, rate);
  }
  double khz = (double)rate / 1000.0;
  char label[64];
  if (rate % 1000 == 0) snprintf(label, sizeof(label), "%d kHz · F32", rate / 1000);
  else snprintf(label, sizeof(label), "%.1f kHz · F32", khz);
  printf("{\"event\":\"audio_format\",\"data\":{\"rate\":%d,\"format\":\"F32LE\",\"channels\":%u,\"label\":\"%s\"}}\n",
         rate, info.channels ? info.channels : 2u, label);
  fflush(stdout);
}

static const struct pw_stream_events stream_events = {
  PW_VERSION_STREAM_EVENTS,
  .param_changed = on_param_changed,
  .process = on_process,
};

static void do_quit(void *userdata, int signal_number) {
  (void)signal_number;
  MeterApp *app = (MeterApp *)userdata;
  pw_main_loop_quit(app->loop);
}

static int run_stdin_test(MeterApp *app) {
  float buf[2048 * 2];
  for (;;) {
    size_t got = fread(buf, sizeof(float) * 2, 2048, stdin);
    if (got == 0) break;
    feed_stereo_f32(app, buf, (int)got);
  }
  if (app->accum_frames > 0) emit_frame(app);
  return 0;
}

int main(int argc, char *argv[]) {
  const char *target = "spotify";
  int fps = 12;
  bool mini_only = false;
  bool stdin_test = false;

  for (int i = 1; i < argc; i++) {
    if (strcmp(argv[i], "--target") == 0 && i + 1 < argc) {
      target = argv[++i];
    } else if (strcmp(argv[i], "--fps") == 0 && i + 1 < argc) {
      fps = atoi(argv[++i]);
      if (fps < 5) fps = 5;
      if (fps > 60) fps = 60;
    } else if (strcmp(argv[i], "--mini-only") == 0) {
      mini_only = true;
    } else if (strcmp(argv[i], "--stdin-test") == 0) {
      stdin_test = true;
    }
  }

  MeterApp app;
  memset(&app, 0, sizeof(app));
  app.fps = fps;
  app.mini_only = mini_only;
  init_dsp_tables(&app, SAMPLE_RATE);

  if (stdin_test) {
    return run_stdin_test(&app);
  }

  pw_init(&argc, &argv);
  app.loop = pw_main_loop_new(NULL);
  if (!app.loop) {
    fprintf(stderr, "dotui-meter: failed to create pw_main_loop\n");
    return 1;
  }

  pw_loop_add_signal(pw_main_loop_get_loop(app.loop), SIGINT, do_quit, &app);
  pw_loop_add_signal(pw_main_loop_get_loop(app.loop), SIGTERM, do_quit, &app);

  struct pw_properties *props = pw_properties_new(
      PW_KEY_MEDIA_TYPE, "Audio",
      PW_KEY_MEDIA_CATEGORY, "Capture",
      PW_KEY_MEDIA_ROLE, "Music",
      PW_KEY_NODE_NAME, "dotui-meter",
      PW_KEY_NODE_PASSIVE, "true",
      PW_KEY_TARGET_OBJECT, target,
      NULL);

  app.stream = pw_stream_new_simple(
      pw_main_loop_get_loop(app.loop),
      "dotui-meter",
      props,
      &stream_events,
      &app);

  if (!app.stream) {
    fprintf(stderr, "dotui-meter: failed to create pw_stream\n");
    pw_main_loop_destroy(app.loop);
    pw_deinit();
    return 1;
  }

  uint8_t pod_buf[1024];
  struct spa_pod_builder b = SPA_POD_BUILDER_INIT(pod_buf, sizeof(pod_buf));
  const struct spa_pod *params[1];
  struct spa_audio_info_raw req = SPA_AUDIO_INFO_RAW_INIT(
      .format = SPA_AUDIO_FORMAT_F32,
      .channels = 2,
      .rate = SAMPLE_RATE);
  params[0] = spa_format_audio_raw_build(&b, SPA_PARAM_EnumFormat, &req);

  if (pw_stream_connect(
          app.stream,
          PW_DIRECTION_INPUT,
          PW_ID_ANY,
          PW_STREAM_FLAG_AUTOCONNECT | PW_STREAM_FLAG_MAP_BUFFERS,
          params, 1) < 0) {
    fprintf(stderr, "dotui-meter: pw_stream_connect failed\n");
    pw_stream_destroy(app.stream);
    pw_main_loop_destroy(app.loop);
    pw_deinit();
    return 1;
  }

  pw_main_loop_run(app.loop);

  pw_stream_destroy(app.stream);
  pw_main_loop_destroy(app.loop);
  pw_deinit();
  return 0;
}
