// Gaborator for the browser: the same analysis as JGaborator's JNI wrapper
// (vendor/jgaborator/gaborator/jgaborator.cc), with a plain C API for
// WebAssembly instead of JNI. Each analyse call returns (band, sample index,
// magnitude) triples as floats, exactly as JGaborator hands them to Java.
#include "gaborator-1.7/gaborator/gaborator.h"
#include <cmath>
#include <vector>
#include <emscripten/emscripten.h>

struct State {
  gaborator::parameters *params;
  gaborator::analyzer<float> *analyzer;
  gaborator::coefs<float> *coefs;
  int64_t t_in;
  int min_band;
  int sample_rate;
  int64_t anal_support;
  std::vector<float> out;
};

extern "C" {

EMSCRIPTEN_KEEPALIVE
State *gab_create(int blocksize, double fs, int bands_per_octave, double ff_min, double ff_ref, double ff_max,
                  double overlap, double max_error) {
  State *s = new State();
  s->params = new gaborator::parameters(bands_per_octave, ff_min / fs, ff_ref / fs, overlap, max_error);
  s->analyzer = new gaborator::analyzer<float>(*s->params);
  s->coefs = new gaborator::coefs<float>(*s->analyzer);
  int interesting_bands = ceil(bands_per_octave * log(ff_max / ff_min) / log(2.0f));
  int total_bands = ceil(bands_per_octave * log(fs / 2.0 / ff_min) / log(2.0f));
  s->anal_support = (int64_t)ceil(s->analyzer->analysis_support());
  s->min_band = total_bands - interesting_bands;
  s->sample_rate = (int)fs;
  s->t_in = 0;
  return s;
}

EMSCRIPTEN_KEEPALIVE
int gab_latency(State *s) { return (int)s->anal_support; }

// Band centres in Hz, -1 below the bands kept, as JGaborator's bandcenters().
EMSCRIPTEN_KEEPALIVE
int gab_band_count(State *s) { return s->analyzer->bandpass_bands_end() + 1; }

EMSCRIPTEN_KEEPALIVE
float gab_band_center(State *s, int i) {
  int max_band = s->analyzer->bandpass_bands_end();
  if (i >= max_band) return 0;  // JNI leaves the last slot uninitialised; it's never > 0 in practice
  return i < s->min_band ? -1 : s->analyzer->band_ff(i) * s->sample_rate;
}

// Analyses a block; returns how many floats (3 per coefficient) are at gab_output().
EMSCRIPTEN_KEEPALIVE
int gab_analyse(State *s, const float *block, int blocksize) {
  s->out.clear();
  s->analyzer->analyze(block, s->t_in, s->t_in + blocksize, *s->coefs);
  int64_t st0 = s->t_in - s->anal_support;
  int64_t st1 = s->t_in - s->anal_support + blocksize;
  apply(
      *s->analyzer, *s->coefs,
      [&](std::complex<float> coef, int band, int64_t sample) {
        if (band >= s->min_band) {
          s->out.push_back((float)band);
          s->out.push_back((float)sample);
          s->out.push_back(std::abs(coef));
        }
      },
      st0, st1);
  s->t_in += (int64_t)blocksize;
  int64_t t_out = s->t_in - s->anal_support;
  forget_before(*s->analyzer, *s->coefs, t_out - blocksize);
  return (int)s->out.size();
}

EMSCRIPTEN_KEEPALIVE
const float *gab_output(State *s) { return s->out.data(); }

EMSCRIPTEN_KEEPALIVE
void gab_free(State *s) {
  delete s->analyzer;
  delete s->coefs;
  delete s->params;
  delete s;
}

EMSCRIPTEN_KEEPALIVE
float *gab_alloc_floats(int n) { return new float[n]; }

EMSCRIPTEN_KEEPALIVE
void gab_free_floats(float *p) { delete[] p; }
}
