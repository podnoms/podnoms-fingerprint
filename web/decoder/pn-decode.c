// ffmpeg in the browser, audio only: decodes a whole file held in memory to
// 16 kHz mono 16-bit samples, as Panako has the sidecar's ffmpeg do
//   ffmpeg -i <file> -vn -ar 16000 -ac 1 -sample_fmt s16 -f s16le pipe:1
// with the same decoders and the same resampler (libswresample), and reads the
// tags server/tags.py reads with ffprobe (the format's artist, title, and
// publisher or label).
#include <libavformat/avformat.h>
#include <libavcodec/avcodec.h>
#include <libswresample/swresample.h>
#include <libavutil/opt.h>
#include <string.h>
#include <emscripten/emscripten.h>

typedef struct { const uint8_t *data; int64_t size; int64_t pos; } Memory;

static int read_packet(void *opaque, uint8_t *buf, int size) {
  Memory *m = opaque;
  int64_t left = m->size - m->pos;
  if (left <= 0) return AVERROR_EOF;
  if (size > left) size = (int)left;
  memcpy(buf, m->data + m->pos, size);
  m->pos += size;
  return size;
}

static int64_t seek(void *opaque, int64_t offset, int whence) {
  Memory *m = opaque;
  if (whence == AVSEEK_SIZE) return m->size;
  whence &= ~AVSEEK_FORCE;
  int64_t to = whence == SEEK_SET ? offset : whence == SEEK_CUR ? m->pos + offset : m->size + offset;
  if (to < 0 || to > m->size) return -1;
  m->pos = to;
  return to;
}

static int16_t *out = NULL;
static int64_t out_len = 0, out_cap = 0;
static char error_text[256];
// artist, title, label: the file's tags, empty when it has none.
static char tag_text[3][1024];

static int append(const int16_t *samples, int n) {
  if (out_len + n > out_cap) {
    int64_t cap = out_cap ? out_cap * 2 : 1 << 20;
    while (cap < out_len + n) cap *= 2;
    int16_t *grown = realloc(out, cap * sizeof(int16_t));
    if (!grown) return -1;
    out = grown;
    out_cap = cap;
  }
  memcpy(out + out_len, samples, n * sizeof(int16_t));
  out_len += n;
  return 0;
}

EMSCRIPTEN_KEEPALIVE int16_t *pn_samples(void) { return out; }
EMSCRIPTEN_KEEPALIVE int pn_sample_count(void) { return (int)out_len; }
EMSCRIPTEN_KEEPALIVE const char *pn_error(void) { return error_text; }
EMSCRIPTEN_KEEPALIVE const char *pn_tag(int i) { return i >= 0 && i < 3 ? tag_text[i] : ""; }

// Keys are matched without regard to case, as tags.py lowercases them.
static void read_tags(AVDictionary *metadata) {
  const char *keys[3][2] = {{"artist", NULL}, {"title", NULL}, {"publisher", "label"}};
  for (int i = 0; i < 3; i++) {
    tag_text[i][0] = 0;
    for (int k = 0; k < 2 && keys[i][k]; k++) {
      const AVDictionaryEntry *entry = av_dict_get(metadata, keys[i][k], NULL, 0);
      if (entry && entry->value && entry->value[0]) {
        snprintf(tag_text[i], sizeof tag_text[i], "%s", entry->value);
        break;
      }
    }
  }
}
EMSCRIPTEN_KEEPALIVE uint8_t *pn_alloc(int size) { return av_malloc(size); }
EMSCRIPTEN_KEEPALIVE void pn_free(void *p) { av_free(p); }
EMSCRIPTEN_KEEPALIVE void pn_reset(void) { free(out); out = NULL; out_len = out_cap = 0; }

static int fail(const char *what, int err) {
  char reason[128] = "";
  if (err) av_strerror(err, reason, sizeof reason);
  snprintf(error_text, sizeof error_text, "%s%s%s", what, err ? ": " : "", reason);
  return -1;
}

// Decodes `size` bytes at `data`; 0 on success, then pn_samples/pn_sample_count.
EMSCRIPTEN_KEEPALIVE int pn_decode(const uint8_t *data, int size) {
  av_log_set_level(AV_LOG_QUIET);
  pn_reset();
  error_text[0] = 0;
  for (int i = 0; i < 3; i++) tag_text[i][0] = 0;
  Memory memory = {data, size, 0};
  int result = -1, err;
  AVFormatContext *format = NULL;
  AVCodecContext *codec = NULL;
  SwrContext *swr = NULL;
  AVPacket *packet = av_packet_alloc();
  AVFrame *frame = av_frame_alloc();
  uint8_t *io_buffer = av_malloc(65536);
  AVIOContext *io = avio_alloc_context(io_buffer, 65536, 0, &memory, read_packet, NULL, seek);
  format = avformat_alloc_context();
  format->pb = io;
  if ((err = avformat_open_input(&format, NULL, NULL, NULL)) < 0) { fail("Not an audio file this can read", err); goto done; }
  if ((err = avformat_find_stream_info(format, NULL)) < 0) { fail("Couldn't read the file", err); goto done; }
  read_tags(format->metadata);
  int stream = av_find_best_stream(format, AVMEDIA_TYPE_AUDIO, -1, -1, NULL, 0);
  if (stream < 0) { fail("No audio in this file", 0); goto done; }
  AVCodecParameters *params = format->streams[stream]->codecpar;
  const AVCodec *decoder = avcodec_find_decoder(params->codec_id);
  if (!decoder) { snprintf(error_text, sizeof error_text, "Unsupported audio (%s)", avcodec_get_name(params->codec_id)); goto done; }
  codec = avcodec_alloc_context3(decoder);
  avcodec_parameters_to_context(codec, params);
  codec->pkt_timebase = format->streams[stream]->time_base;
  if ((err = avcodec_open2(codec, decoder, NULL)) < 0) { fail("Couldn't open the decoder", err); goto done; }

  AVChannelLayout mono = AV_CHANNEL_LAYOUT_MONO;
  int16_t buffer[16384];
  while (av_read_frame(format, packet) >= 0) {
    if (packet->stream_index == stream && avcodec_send_packet(codec, packet) >= 0) {
      while (avcodec_receive_frame(codec, frame) >= 0) {
        if (!swr) {
          if (swr_alloc_set_opts2(&swr, &mono, AV_SAMPLE_FMT_S16, 16000, &frame->ch_layout, frame->format, frame->sample_rate, 0, NULL) < 0 ||
              swr_init(swr) < 0) { fail("Couldn't set up resampling", 0); goto done; }
        }
        const uint8_t **in = (const uint8_t **)frame->extended_data;
        int n = swr_convert(swr, (uint8_t *[]){(uint8_t *)buffer}, 16384, in, frame->nb_samples);
        if (n > 0 && append(buffer, n) < 0) { fail("Out of memory", 0); goto done; }
      }
    }
    av_packet_unref(packet);
  }
  avcodec_send_packet(codec, NULL);
  while (avcodec_receive_frame(codec, frame) >= 0) {
    if (!swr) continue;
    int n = swr_convert(swr, (uint8_t *[]){(uint8_t *)buffer}, 16384, (const uint8_t **)frame->extended_data, frame->nb_samples);
    if (n > 0) append(buffer, n);
  }
  if (swr) {
    int n;
    while ((n = swr_convert(swr, (uint8_t *[]){(uint8_t *)buffer}, 16384, NULL, 0)) > 0) append(buffer, n);
  }
  result = out_len > 0 ? 0 : fail("No audio decoded", 0);
done:
  swr_free(&swr);
  avcodec_free_context(&codec);
  avformat_close_input(&format);
  if (io) { av_freep(&io->buffer); avio_context_free(&io); }
  av_packet_free(&packet);
  av_frame_free(&frame);
  return result;
}
