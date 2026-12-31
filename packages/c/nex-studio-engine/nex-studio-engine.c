/* The engine of NEX Studio: scenes, preview, recording and live streaming with libobs.
 *
 * It is a process of its own. nex-studio sends one JSON object per line and gets
 * events back in the same way. When the window goes away or crashes, stdin ends,
 * and the engine then finishes the running recording before it leaves.
 *
 * libobs is part of OBS Studio, Copyright (C) the OBS Project contributors, GPL-2.0-or-later.
 * This program: Copyright (C) 2026 NEX OS Project, GPL-3.0-or-later.
 */
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/statvfs.h>
#include <time.h>
#include <unistd.h>

#include <X11/Xlib.h>
#include <graphics/vec4.h>
#include <media-io/media-remux.h>
#include <obs-nix-platform.h>
#include <obs.h>
#include <util/platform.h>

#include "window.h"

#define PLUGINS "/usr/lib/x86_64-linux-gnu/obs-plugins/"
#define DATA "/usr/share/obs/obs-plugins/"
#define MAX_ITEMS 32
#define SPARE (500ULL * 1000 * 1000) /* bytes that stay free on the disk */

struct item {
	char id[40];
	obs_source_t *source;
	obs_sceneitem_t *place;
	uint32_t w, h;
};

struct meter {
	const char *name;
	uint32_t channel;
	const char *kind;
	obs_source_t *source;
	obs_volmeter_t *volmeter;
	_Atomic float peak;
};

static struct item items[MAX_ITEMS];
static size_t item_count;
static obs_scene_t *scene;
static obs_display_t *display;
static _Atomic(obs_sceneitem_t *) selected; /* only compared and read inside the scene's lock */
static struct meter meters[] = {
	{.name = "computer", .channel = 1, .kind = "pulse_output_capture"},
	{.name = "microphone", .channel = 2, .kind = "pulse_input_capture"},
};
#define METERS (sizeof(meters) / sizeof(meters[0]))

static obs_output_t *output;
static obs_encoder_t *video_encoder, *audio_encoder;
static char *path, *wanted; /* the file being written, and the MP4 to make from it */
static atomic_bool stopped;
static atomic_int stop_code;
static uint64_t began;

/* The live stream. It has its own output, and a recording at the same time shares its encoders. */
enum { LIVE_CONNECTING, LIVE_ON, LIVE_AGAIN };
static obs_output_t *live;
static obs_service_t *live_service;
static obs_encoder_t *live_video, *live_audio;
static char *live_key; /* never sent back, and taken out of every message */
static atomic_bool live_stopped;
static atomic_int live_code, live_state;
static _Atomic uint64_t live_began;

static volatile sig_atomic_t leave;
static FILE *events;
static pthread_mutex_t out_lock = PTHREAD_MUTEX_INITIALIZER;

static void on_signal(int sig)
{
	(void)sig;
	leave = 1;
}

static void send(obs_data_t *data)
{
	const char *json = obs_data_get_json(data);
	pthread_mutex_lock(&out_lock);
	if (json)
		for (const char *c = json; *c; c++)
			fputc(*c == '\n' ? ' ' : *c, events); /* one line per event */
	fputc('\n', events);
	fflush(events);
	pthread_mutex_unlock(&out_lock);
	obs_data_release(data);
}

static obs_data_t *event(const char *name)
{
	obs_data_t *d = obs_data_create();
	obs_data_set_string(d, "event", name);
	return d;
}

static void problem(const char *what, const char *detail)
{
	obs_data_t *d = event("error");
	obs_data_set_string(d, "what", what);
	obs_data_set_string(d, "detail", detail ? detail : "");
	send(d);
}

/* Without the key of the live stream. */
static void hide_key(char *text)
{
	const size_t n = live_key ? strlen(live_key) : 0;
	for (char *at = text; n && (at = strstr(at, live_key)); at += n)
		memset(at, '*', n);
}

static void on_log(int level, const char *format, va_list args, void *unused)
{
	(void)unused;
	if (level > LOG_WARNING)
		return;
	char text[2048];
	vsnprintf(text, sizeof(text), format, args);
	hide_key(text);
	fprintf(stderr, "%s\n", text);
}

/* ---- Picture */

static const char *kind_id(const char *kind)
{
	static const char *const names[][2] = {{"screen", "xshm_input"},
					       {"window", "xcomposite_input"},
					       {"webcam", "v4l2_input"},
					       {"image", "image_source"},
					       {"text", "text_ft2_source_v2"},
					       {"microphone", "pulse_input_capture"},
					       {"color", "color_source_v3"}};
	for (size_t i = 0; i < sizeof(names) / sizeof(names[0]); i++)
		if (strcmp(kind, names[i][0]) == 0)
			return names[i][1];
	return NULL;
}

static struct item *find(const char *id)
{
	for (size_t i = 0; i < item_count; i++)
		if (strcmp(items[i].id, id) == 0)
			return &items[i];
	return NULL;
}

static void box(float x, float y, float w, float h)
{
	gs_matrix_push();
	gs_matrix_translate3f(x, y, 0.0f);
	gs_draw_sprite(NULL, 0, (uint32_t)(w < 1.0f ? 1.0f : w), (uint32_t)(h < 1.0f ? 1.0f : h));
	gs_matrix_pop();
}

static bool draw_frame(obs_scene_t *s, obs_sceneitem_t *it, void *thickness)
{
	(void)s;
	if (it != atomic_load(&selected) || !obs_sceneitem_visible(it))
		return true;
	struct vec2 pos, size;
	const float t = *(float *)thickness;
	obs_sceneitem_get_pos(it, &pos);
	obs_sceneitem_get_bounds(it, &size);
	gs_effect_t *solid = obs_get_base_effect(OBS_EFFECT_SOLID);
	struct vec4 color;
	vec4_set(&color, 0.0f, 0.9f, 1.0f, 1.0f);
	gs_effect_set_vec4(gs_effect_get_param_by_name(solid, "color"), &color);
	while (gs_effect_loop(solid, "Solid")) {
		box(pos.x, pos.y, size.x, t);
		box(pos.x, pos.y + size.y - t, size.x, t);
		box(pos.x, pos.y, t, size.y);
		box(pos.x + size.x - t, pos.y, t, size.y);
		box(pos.x + size.x - 6 * t, pos.y + size.y - 6 * t, 6 * t, 6 * t); /* the corner that changes the size */
	}
	return false;
}

/* The canvas in the middle of the window, as large as it fits. nex-studio places the pointer with the same sum. */
static void draw(void *unused, uint32_t cx, uint32_t cy)
{
	(void)unused;
	struct obs_video_info v;
	if (!obs_get_video_info(&v) || !cx || !cy)
		return;
	const float sx = (float)cx / (float)v.base_width, sy = (float)cy / (float)v.base_height, k = sx < sy ? sx : sy;
	const int w = (int)((float)v.base_width * k), h = (int)((float)v.base_height * k);
	gs_viewport_push();
	gs_projection_push();
	gs_ortho(0.0f, (float)v.base_width, 0.0f, (float)v.base_height, -100.0f, 100.0f);
	gs_set_viewport(((int)cx - w) / 2, ((int)cy - h) / 2, w, h);
	obs_render_main_texture();
	float thickness = 2.0f / k;
	obs_scene_enum_items(scene, draw_frame, &thickness);
	gs_projection_pop();
	gs_viewport_pop();
}

static bool open_plugin(const char *name)
{
	/* Only these files of Debian's package are loaded, never plugins from the home folder. */
	char file[256], data[256];
	obs_module_t *module;
	snprintf(file, sizeof(file), PLUGINS "%s.so", name);
	snprintf(data, sizeof(data), DATA "%s", name);
	return obs_open_module(&module, file, data) == MODULE_SUCCESS && obs_init_module(module);
}

static bool set_video(obs_data_t *c)
{
	struct obs_video_info v = {
		.graphics_module = "libobs-opengl.so.30",
		.fps_num = (uint32_t)obs_data_get_int(c, "fps"),
		.fps_den = 1,
		.base_width = (uint32_t)obs_data_get_int(c, "width"),
		.base_height = (uint32_t)obs_data_get_int(c, "height"),
		.output_width = (uint32_t)obs_data_get_int(c, "out_width") & ~1U,
		.output_height = (uint32_t)obs_data_get_int(c, "out_height") & ~1U,
		.output_format = VIDEO_FORMAT_NV12,
		.gpu_conversion = true,
		.colorspace = VIDEO_CS_709,
		.range = VIDEO_RANGE_PARTIAL,
		.scale_type = OBS_SCALE_BICUBIC,
	};
	if (v.base_width < 32 || v.base_height < 32 || v.base_width > 16384 || v.base_height > 16384 || v.output_width < 32 || v.output_height < 32 ||
	    v.output_width > 7680 || v.output_height > 4320 || v.fps_num < 1 || v.fps_num > 120) {
		problem("video", "bad size");
		return false;
	}
	const int r = obs_reset_video(&v);
	if (r != OBS_VIDEO_SUCCESS) {
		char text[32];
		snprintf(text, sizeof(text), "%d", r);
		problem(r == OBS_VIDEO_CURRENTLY_ACTIVE ? "busy" : "video", text);
		return false;
	}
	return true;
}

static void do_start(obs_data_t *c)
{
	if (!set_video(c))
		return;
	if (!scene) {
		static const char *const plugins[] = {"image-source", "linux-capture", "linux-v4l2", "linux-pulseaudio", "text-freetype2", "obs-ffmpeg", "obs-x264"};
		const struct obs_audio_info a = {.samples_per_sec = 48000, .speakers = SPEAKERS_STEREO};
		if (!obs_reset_audio(&a))
			problem("audio", "");
		for (size_t i = 0; i < sizeof(plugins) / sizeof(plugins[0]); i++)
			if (!open_plugin(plugins[i]))
				problem("plugin", plugins[i]);
		register_window_source();
		obs_post_load_modules();
		scene = obs_scene_create("Scene");
		obs_set_output_source(0, obs_scene_get_source(scene));
	}
	obs_data_t *d = event("ready");
	obs_data_set_string(d, "engine", obs_get_version_string());
	send(d);
}

static void do_preview(obs_data_t *c)
{
	const uint32_t w = (uint32_t)obs_data_get_int(c, "width"), h = (uint32_t)obs_data_get_int(c, "height");
	if (display) {
		obs_display_resize(display, w, h);
		return;
	}
	const struct gs_init_data g = {
		.cx = w,
		.cy = h,
		.format = GS_BGRX,
		.zsformat = GS_ZS_NONE,
		.window = {.id = (uint32_t)obs_data_get_int(c, "window"), .display = obs_get_nix_platform_display()},
	};
	display = obs_display_create(&g, 0xFF0E0906); /* the colour of NEX OS behind the picture, as ABGR */
	if (display)
		obs_display_add_draw_callback(display, draw, NULL);
	else
		problem("preview", "");
}

static void do_list(obs_data_t *c)
{
	const char *kind = obs_data_get_string(c, "kind"), *id = kind_id(kind);
	static const char *const keys[][2] = {{"screen", "screen"}, {"window", "capture_window"}, {"webcam", "device_id"}, {"microphone", "device_id"}};
	const char *key = NULL;
	for (size_t i = 0; i < 4; i++)
		if (strcmp(kind, keys[i][0]) == 0)
			key = keys[i][1];
	obs_data_t *d = event("list");
	obs_data_set_string(d, "kind", kind);
	obs_data_array_t *array = obs_data_array_create();
	/* These plugins look at the settings of a source, so they need one. The camera of this one
	 * does not exist: asking for the list must not switch a real camera on. */
	obs_source_t *asked = NULL;
	if (id && key && strcmp(kind, "microphone") != 0) {
		obs_data_t *none = obs_data_create();
		obs_data_set_string(none, "device_id", "/dev/null");
		asked = obs_source_create_private(id, "list", none);
		obs_data_release(none);
	}
	obs_properties_t *all = asked ? obs_source_properties(asked) : id && key ? obs_get_source_properties(id) : NULL;
	obs_property_t *p = all ? obs_properties_get(all, key) : NULL;
	if (p && obs_property_get_type(p) == OBS_PROPERTY_LIST) {
		const bool number = obs_property_list_format(p) == OBS_COMBO_FORMAT_INT;
		for (size_t i = 0; i < obs_property_list_item_count(p); i++) {
			if (obs_property_list_item_disabled(p, i))
				continue;
			obs_data_t *one = obs_data_create();
			obs_data_set_string(one, "name", obs_property_list_item_name(p, i));
			if (number)
				obs_data_set_int(one, "value", obs_property_list_item_int(p, i));
			else
				obs_data_set_string(one, "value", obs_property_list_item_string(p, i));
			obs_data_array_push_back(array, one);
			obs_data_release(one);
		}
	}
	obs_properties_destroy(all);
	obs_source_release(asked);
	obs_data_set_array(d, "items", array);
	obs_data_array_release(array);
	send(d);
}

static void do_place(struct item *it, obs_data_t *c)
{
	const struct vec2 pos = {.x = (float)obs_data_get_double(c, "x"), .y = (float)obs_data_get_double(c, "y")};
	const struct vec2 size = {.x = (float)obs_data_get_double(c, "w"), .y = (float)obs_data_get_double(c, "h")};
	obs_sceneitem_set_bounds_type(it->place, OBS_BOUNDS_SCALE_INNER);
	obs_sceneitem_set_bounds(it->place, &size);
	obs_sceneitem_set_pos(it->place, &pos);
}

/* A window has another number after a restart. Take the one with the same name and class. */
static void find_window(obs_data_t *settings)
{
	const char *saved = obs_data_get_string(settings, "capture_window"), *rest = strstr(saved, "\r\n");
	obs_properties_t *all = NULL;
	obs_property_t *p = NULL;
	obs_source_t *asked = rest ? obs_source_create_private(kind_id("window"), "list", NULL) : NULL;
	if (asked) {
		all = obs_source_properties(asked);
		p = obs_properties_get(all, "capture_window");
	}
	const char *same = NULL;
	for (size_t i = 0; p && i < obs_property_list_item_count(p); i++) {
		const char *value = obs_property_list_item_string(p, i), *r = value ? strstr(value, "\r\n") : NULL;
		if (r && strcmp(r, rest) == 0 && (!same || strcmp(value, saved) == 0))
			same = value;
	}
	if (same)
		obs_data_set_string(settings, "capture_window", same);
	obs_properties_destroy(all);
	obs_source_release(asked);
}

static void do_add(obs_data_t *c)
{
	const char *id = obs_data_get_string(c, "id"), *kind = kind_id(obs_data_get_string(c, "kind"));
	if (!scene || !kind || !*id || find(id) || item_count == MAX_ITEMS) {
		problem("add", id);
		return;
	}
	obs_data_t *settings = obs_data_get_obj(c, "settings");
	const bool window = strcmp(kind, kind_id("window")) == 0;
	if (window && settings)
		find_window(settings);
	obs_source_t *source = obs_source_create(kind, id, settings, NULL);
	if (window && source && obs_source_get_width(source) == 0) { /* no GPU, see window.c */
		obs_source_release(source);
		source = obs_source_create(WINDOW_SOURCE, id, settings, NULL);
	}
	obs_data_release(settings);
	if (!source) {
		problem("add", id);
		return;
	}
	struct item *it = &items[item_count++];
	*it = (struct item){.source = source, .place = obs_scene_add(scene, source)};
	snprintf(it->id, sizeof(it->id), "%s", id);
	/* Sound comes only from the two meters below, so that nothing is recorded unnoticed. */
	obs_source_set_audio_mixers(source, 0);
	do_place(it, c);
}

static void do_remove(struct item *it)
{
	obs_sceneitem_t *place = it->place;
	atomic_compare_exchange_strong(&selected, &place, NULL);
	obs_sceneitem_remove(it->place);
	obs_source_release(it->source);
	*it = items[--item_count];
}

/* ---- Sound */

static void on_level(void *data, const float magnitude[MAX_AUDIO_CHANNELS], const float peak[MAX_AUDIO_CHANNELS], const float input[MAX_AUDIO_CHANNELS])
{
	(void)magnitude;
	(void)input;
	struct meter *m = data;
	float top = peak[0] > peak[1] ? peak[0] : peak[1];
	if (!(top > -96.0f)) /* also when it is not a number */
		top = -96.0f;
	atomic_store(&m->peak, top);
}

static void quiet(struct meter *m)
{
	if (!m->source)
		return;
	obs_volmeter_remove_callback(m->volmeter, on_level, m);
	obs_volmeter_destroy(m->volmeter);
	obs_set_output_source(m->channel, NULL);
	obs_source_release(m->source);
	m->volmeter = NULL;
	m->source = NULL;
}

static void do_audio(obs_data_t *c)
{
	for (size_t i = 0; i < METERS; i++) {
		struct meter *m = &meters[i];
		if (strcmp(m->name, obs_data_get_string(c, "what")) != 0)
			continue;
		if (!obs_data_get_bool(c, "on")) {
			quiet(m);
			return;
		}
		const char *device = obs_data_get_string(c, "device");
		obs_data_t *settings = obs_data_create();
		obs_data_set_string(settings, "device_id", *device ? device : "default");
		if (m->source) {
			obs_source_update(m->source, settings);
		} else {
			m->source = obs_source_create(m->kind, m->name, settings, NULL);
			if (m->source) {
				atomic_store(&m->peak, -96.0f);
				m->volmeter = obs_volmeter_create(OBS_FADER_LOG);
				obs_volmeter_add_callback(m->volmeter, on_level, m);
				obs_volmeter_attach_source(m->volmeter, m->source);
				obs_set_output_source(m->channel, m->source);
			} else {
				problem("audio", m->name);
			}
		}
		obs_data_release(settings);
		if (m->source)
			obs_source_set_volume(m->source, (float)obs_data_get_double(c, "volume"));
		return;
	}
}

/* ---- Recording */

static void on_stop(void *unused, calldata_t *data)
{
	(void)unused;
	atomic_store(&stop_code, (int)calldata_int(data, "code"));
	atomic_store(&stopped, true);
}

static void forget_output(void)
{
	if (output)
		signal_handler_disconnect(obs_output_get_signal_handler(output), "stop", on_stop, NULL);
	obs_output_release(output);
	obs_encoder_release(video_encoder);
	obs_encoder_release(audio_encoder);
	output = NULL;
	video_encoder = audio_encoder = NULL;
	free(path);
	free(wanted);
	path = wanted = NULL;
}

static uint64_t free_bytes(const char *file)
{
	char folder[4096];
	snprintf(folder, sizeof(folder), "%s", file);
	char *slash = strrchr(folder, '/');
	struct statvfs s;
	if (!slash)
		return 0;
	*slash = '\0';
	return statvfs(*folder ? folder : "/", &s) == 0 ? (uint64_t)s.f_bavail * s.f_frsize : 0;
}

static void do_record(obs_data_t *c)
{
	const char *file = obs_data_get_string(c, "path"), *mp4 = obs_data_get_string(c, "mp4");
	if (output || !scene) {
		problem("busy", "");
		return;
	}
	if (*file != '/' || os_file_exists(file) || (*mp4 && os_file_exists(mp4))) {
		problem("file", file);
		return;
	}
	if (free_bytes(file) < 2 * SPARE) {
		problem("space", "");
		return;
	}
	obs_data_t *v = obs_data_create(), *a = obs_data_create(), *o = obs_data_create();
	const bool shared = live != NULL; /* encoding once is enough */
	obs_data_set_string(v, "rate_control", "CRF");
	obs_data_set_int(v, "crf", obs_data_get_int(c, "crf"));
	obs_data_set_string(v, "preset", "veryfast");
	obs_data_set_string(v, "profile", "high");
	obs_data_set_int(v, "keyint_sec", 2);
	obs_data_set_int(a, "bitrate", 192);
	obs_data_set_string(o, "path", file);
	video_encoder = shared ? obs_encoder_get_ref(live_video) : obs_video_encoder_create("obs_x264", "video", v, NULL);
	audio_encoder = shared ? obs_encoder_get_ref(live_audio) : obs_audio_encoder_create("ffmpeg_aac", "sound", a, 0, NULL);
	output = obs_output_create("ffmpeg_muxer", "recording", o, NULL);
	obs_data_release(v);
	obs_data_release(a);
	obs_data_release(o);
	if (!video_encoder || !audio_encoder || !output) {
		problem("record", "encoder");
		forget_output();
		return;
	}
	path = strdup(file);
	wanted = *mp4 ? strdup(mp4) : NULL;
	if (!shared) {
		obs_encoder_set_video(video_encoder, obs_get_video());
		obs_encoder_set_audio(audio_encoder, obs_get_audio());
	}
	obs_output_set_video_encoder(output, video_encoder);
	obs_output_set_audio_encoder(output, audio_encoder, 0);
	atomic_store(&stopped, false);
	signal_handler_connect(obs_output_get_signal_handler(output), "stop", on_stop, NULL);
	if (!obs_output_start(output)) {
		problem("record", obs_output_get_last_error(output));
		forget_output();
		return;
	}
	began = os_gettime_ns();
	send(event("recording"));
}

static bool keep_going(void *unused, float percent)
{
	(void)unused;
	(void)percent;
	return true;
}

/* The recording is an MKV. It stays readable after a power cut, without the last megabyte, which
 * ffmpeg's helper had not written yet. An MP4 is made from it at the end. */
static bool make_mp4(void)
{
	media_remux_job_t job = NULL;
	bool good = media_remux_job_create(&job, path, wanted) && media_remux_job_process(job, keep_going, NULL);
	media_remux_job_destroy(job);
	if (good && os_get_file_size(wanted) > 0) {
		unlink(path); /* our own file, and its copy is complete */
		return true;
	}
	return false;
}

static void finish(void)
{
	const int code = atomic_load(&stop_code);
	const char *detail = obs_output_get_last_error(output);
	obs_data_t *d = event("saved");
	bool good = code == OBS_OUTPUT_SUCCESS && os_get_file_size(path) > 0;
	const char *file = path;
	if (good && wanted && make_mp4())
		file = wanted;
	obs_data_set_bool(d, "good", good);
	obs_data_set_string(d, "path", file);
	obs_data_set_string(d, "detail", detail ? detail : "");
	obs_data_set_int(d, "code", code);
	send(d);
	forget_output();
}

/* ---- Live stream */

/* The service of a stream: an address and a key. OBS has a plugin for that, but it also
 * fetches lists from the internet, and nothing may go out before the user goes live. */
struct target {
	char *server, *key;
};

static const char *target_name(void *unused)
{
	(void)unused;
	return "NEX Studio";
}

static void *target_create(obs_data_t *settings, obs_service_t *service)
{
	(void)service;
	struct target *t = calloc(1, sizeof(*t));
	if (t) {
		t->server = strdup(obs_data_get_string(settings, "server"));
		t->key = strdup(obs_data_get_string(settings, "key"));
	}
	return t;
}

static void target_destroy(void *data)
{
	struct target *t = data;
	free(t->server);
	free(t->key);
	free(t);
}

static const char *target_protocol(void *data)
{
	return strncmp(((struct target *)data)->server, "rtmps:", 6) == 0 ? "RTMPS" : "RTMP";
}

static const char *target_info(void *data, uint32_t type)
{
	const struct target *t = data;
	return type == OBS_SERVICE_CONNECT_INFO_SERVER_URL ? t->server : type == OBS_SERVICE_CONNECT_INFO_STREAM_KEY ? t->key : NULL;
}

static void on_live_start(void *unused, calldata_t *data)
{
	(void)unused;
	(void)data;
	atomic_store(&live_began, os_gettime_ns());
	atomic_store(&live_state, LIVE_ON);
}

static void on_live_again(void *unused, calldata_t *data)
{
	(void)unused;
	(void)data;
	atomic_store(&live_state, LIVE_AGAIN);
}

static void on_live_back(void *unused, calldata_t *data)
{
	(void)unused;
	(void)data;
	atomic_store(&live_state, LIVE_ON);
}

static void on_live_stop(void *unused, calldata_t *data)
{
	(void)unused;
	atomic_store(&live_code, (int)calldata_int(data, "code"));
	atomic_store(&live_stopped, true);
}

static void forget_live(void)
{
	obs_output_release(live);
	obs_service_release(live_service);
	obs_encoder_release(live_video);
	obs_encoder_release(live_audio);
	live = NULL;
	live_service = NULL;
	live_video = live_audio = NULL;
	if (live_key)
		explicit_bzero(live_key, strlen(live_key));
	free(live_key);
	live_key = NULL;
}

static void live_ended(int code, const char *reason)
{
	char text[512];
	snprintf(text, sizeof(text), "%s", reason ? reason : "");
	hide_key(text);
	obs_data_t *d = event("live");
	obs_data_set_string(d, "state", "ended");
	obs_data_set_bool(d, "good", code == OBS_OUTPUT_SUCCESS);
	obs_data_set_int(d, "code", code);
	obs_data_set_string(d, "detail", text);
	forget_live();
	send(d);
}

static void do_live(obs_data_t *c)
{
	const char *server = obs_data_get_string(c, "server"), *key = obs_data_get_string(c, "key");
	const long long rate = obs_data_get_int(c, "bitrate");
	static bool registered;
	if (live || output || !scene) { /* a recording that runs has other encoders */
		problem("busy", "");
		return;
	}
	if ((strncmp(server, "rtmp://", 7) != 0 && strncmp(server, "rtmps://", 8) != 0) || !*key || rate < 300 || rate > 6000) {
		problem("live", "address, key or bitrate");
		return;
	}
	if (!registered) {
		static const struct obs_service_info info = {
			.id = "nex_target",
			.get_name = target_name,
			.create = target_create,
			.destroy = target_destroy,
			.get_protocol = target_protocol,
			.get_connect_info = target_info,
		};
		if (!open_plugin("obs-outputs")) {
			problem("plugin", "obs-outputs");
			return;
		}
		obs_register_service(&info);
		registered = true;
	}
	live_key = strdup(key);
	obs_data_t *v = obs_data_create(), *a = obs_data_create(), *t = obs_data_create();
	obs_data_set_string(v, "rate_control", "CBR");
	obs_data_set_int(v, "bitrate", rate);
	obs_data_set_string(v, "preset", "veryfast");
	obs_data_set_string(v, "profile", "high");
	obs_data_set_int(v, "keyint_sec", 2);
	obs_data_set_int(a, "bitrate", 128);
	obs_data_set_string(t, "server", server);
	obs_data_set_string(t, "key", key);
	live_video = obs_video_encoder_create("obs_x264", "live video", v, NULL);
	live_audio = obs_audio_encoder_create("ffmpeg_aac", "live sound", a, 0, NULL);
	live_service = obs_service_create("nex_target", "target", t, NULL);
	live = obs_output_create("rtmp_output", "live", NULL, NULL);
	obs_data_release(v);
	obs_data_release(a);
	obs_data_release(t);
	if (!live_video || !live_audio || !live_service || !live) {
		live_ended(OBS_OUTPUT_ERROR, "encoder");
		return;
	}
	obs_encoder_set_video(live_video, obs_get_video());
	obs_encoder_set_audio(live_audio, obs_get_audio());
	obs_output_set_video_encoder(live, live_video);
	obs_output_set_audio_encoder(live, live_audio, 0);
	obs_output_set_service(live, live_service);
	obs_output_set_reconnect_settings(live, 8, 2); /* about two minutes, with longer and longer pauses */
	atomic_store(&live_stopped, false);
	atomic_store(&live_state, LIVE_CONNECTING);
	atomic_store(&live_began, 0);
	signal_handler_t *h = obs_output_get_signal_handler(live);
	signal_handler_connect(h, "start", on_live_start, NULL);
	signal_handler_connect(h, "reconnect", on_live_again, NULL);
	signal_handler_connect(h, "reconnect_success", on_live_back, NULL);
	signal_handler_connect(h, "stop", on_live_stop, NULL);
	if (!obs_output_start(live))
		live_ended(OBS_OUTPUT_ERROR, obs_output_get_last_error(live));
}

static void report_live(void)
{
	static const char *const names[] = {"connecting", "on", "again"};
	const uint64_t since = atomic_load(&live_began);
	obs_data_t *d = event("live");
	obs_data_set_string(d, "state", names[atomic_load(&live_state)]);
	obs_data_set_double(d, "seconds", since ? (double)(os_gettime_ns() - since) / 1e9 : 0);
	obs_data_set_int(d, "bytes", (long long)obs_output_get_total_bytes(live));
	obs_data_set_int(d, "dropped", obs_output_get_frames_dropped(live));
	obs_data_set_int(d, "skipped", video_output_get_skipped_frames(obs_get_video()));
	send(d);
}

static void wait_for_live(void)
{
	if (!live)
		return;
	if (!atomic_load(&live_stopped))
		obs_output_stop(live);
	for (int i = 0; i < 60 && !atomic_load(&live_stopped); i++)
		os_sleep_ms(50);
	if (!atomic_load(&live_stopped)) {
		obs_output_force_stop(live);
		for (int i = 0; i < 40 && !atomic_load(&live_stopped); i++)
			os_sleep_ms(50);
	}
	live_ended(atomic_load(&live_code), obs_output_get_last_error(live));
}

/* ---- Commands */

static void handle(const char *line)
{
	obs_data_t *c = obs_data_create_from_json(line);
	if (!c) {
		problem("command", "not JSON");
		return;
	}
	const char *what = obs_data_get_string(c, "do");
	struct item *it = find(obs_data_get_string(c, "id"));
	if (strcmp(what, "start") == 0) {
		do_start(c);
	} else if (!scene) {
		problem("command", "start comes first");
	} else if (strcmp(what, "preview") == 0) {
		do_preview(c);
	} else if (strcmp(what, "list") == 0) {
		do_list(c);
	} else if (strcmp(what, "add") == 0) {
		do_add(c);
	} else if (strcmp(what, "audio") == 0) {
		do_audio(c);
	} else if (strcmp(what, "record") == 0) {
		do_record(c);
	} else if (strcmp(what, "stop") == 0) {
		if (output)
			obs_output_stop(output);
	} else if (strcmp(what, "live") == 0) {
		do_live(c);
	} else if (strcmp(what, "live-stop") == 0) {
		if (live)
			obs_output_stop(live);
	} else if (strcmp(what, "select") == 0) {
		atomic_store(&selected, it ? it->place : NULL);
	} else if (!it) {
		problem("command", what);
	} else if (strcmp(what, "place") == 0) {
		do_place(it, c);
	} else if (strcmp(what, "set") == 0) {
		obs_data_t *settings = obs_data_get_obj(c, "settings");
		obs_source_update(it->source, settings);
		obs_data_release(settings);
	} else if (strcmp(what, "show") == 0) {
		obs_sceneitem_set_visible(it->place, obs_data_get_bool(c, "on"));
	} else if (strcmp(what, "order") == 0) {
		obs_sceneitem_set_order(it->place, obs_data_get_bool(c, "up") ? OBS_ORDER_MOVE_UP : OBS_ORDER_MOVE_DOWN);
	} else if (strcmp(what, "remove") == 0) {
		do_remove(it);
	} else {
		problem("command", what);
	}
	obs_data_release(c);
}

/* Every 100 ms: sizes that changed, sound levels, and the state of the recording. */
static void report(void)
{
	static unsigned round;
	round++;
	for (size_t i = 0; i < item_count; i++) {
		const uint32_t w = obs_source_get_width(items[i].source), h = obs_source_get_height(items[i].source);
		if (w == items[i].w && h == items[i].h)
			continue;
		items[i].w = w;
		items[i].h = h;
		obs_data_t *d = event("size");
		obs_data_set_string(d, "id", items[i].id);
		obs_data_set_int(d, "w", w);
		obs_data_set_int(d, "h", h);
		send(d);
	}
	if (meters[0].source || meters[1].source) {
		obs_data_t *d = event("levels");
		for (size_t i = 0; i < METERS; i++)
			if (meters[i].source)
				obs_data_set_double(d, meters[i].name, (double)atomic_load(&meters[i].peak));
		send(d);
	}
	if (live && atomic_load(&live_stopped))
		live_ended(atomic_load(&live_code), obs_output_get_last_error(live));
	else if (live && round % 5 == 0)
		report_live();
	if (output && atomic_load(&stopped)) {
		finish();
	} else if (output && round % 5 == 0) {
		obs_data_t *d = event("status");
		obs_data_set_double(d, "seconds", (double)(os_gettime_ns() - began) / 1e9);
		obs_data_set_int(d, "bytes", (long long)obs_output_get_total_bytes(output));
		obs_data_set_int(d, "frames", obs_output_get_total_frames(output));
		obs_data_set_int(d, "late", obs_get_lagged_frames());
		obs_data_set_int(d, "skipped", video_output_get_skipped_frames(obs_get_video()));
		send(d);
		if (free_bytes(path) < SPARE) {
			problem("space", "");
			obs_output_stop(output);
		}
	}
}

static void wait_for_output(void)
{
	if (!output)
		return;
	if (!atomic_load(&stopped))
		obs_output_stop(output);
	for (int i = 0; i < 200 && !atomic_load(&stopped); i++)
		os_sleep_ms(50);
	if (!atomic_load(&stopped)) {
		obs_output_force_stop(output);
		os_sleep_ms(500);
	}
	finish();
}

int main(void)
{
	if (geteuid() == 0) {
		fputs("nex-studio-engine must not run as root\n", stderr);
		return 2;
	}
	const struct sigaction sa = {.sa_handler = on_signal};
	sigaction(SIGTERM, &sa, NULL);
	sigaction(SIGINT, &sa, NULL);
	signal(SIGPIPE, SIG_IGN); /* the window can be gone while the video is being finished */
	/* ffmpeg's helper writes to stdout too. Events get a pipe that only this process has. */
	const int out = fcntl(STDOUT_FILENO, F_DUPFD_CLOEXEC, 3);
	events = out < 0 ? NULL : fdopen(out, "w");
	if (!events || dup2(STDERR_FILENO, STDOUT_FILENO) < 0)
		return 1;
	base_set_log_handler(on_log, NULL);
	XInitThreads();
	Display *x = XOpenDisplay(NULL);
	if (!x) {
		fputs("no X11 display\n", stderr);
		return 1;
	}
	obs_set_nix_platform(OBS_NIX_PLATFORM_X11_EGL);
	obs_set_nix_platform_display(x);
	if (!obs_startup("en-US", NULL, NULL))
		return 1;
	obs_add_data_path("/usr/share/obs/libobs/");

	char *line = NULL;
	size_t used = 0, room = 0;
	struct timespec last = {0};
	while (!leave) {
		struct pollfd p = {.fd = STDIN_FILENO, .events = POLLIN};
		const int r = poll(&p, 1, 50);
		if (r < 0 && errno != EINTR)
			break;
		if (r > 0) {
			if (used + 4096 > room) {
				if (room > 1 << 20)
					break;
				room = room ? room * 2 : 16384;
				char *more = realloc(line, room);
				if (!more)
					break;
				line = more;
			}
			const ssize_t n = read(STDIN_FILENO, line + used, room - used - 1);
			if (n <= 0)
				break; /* the window is gone */
			used += (size_t)n;
			line[used] = '\0';
			char *start = line, *end;
			while ((end = memchr(start, '\n', used - (size_t)(start - line)))) {
				*end = '\0';
				if (*start)
					handle(start);
				start = end + 1;
			}
			used -= (size_t)(start - line);
			memmove(line, start, used);
		}
		struct timespec now;
		clock_gettime(CLOCK_MONOTONIC, &now);
		if ((now.tv_sec - last.tv_sec) * 1000 + (now.tv_nsec - last.tv_nsec) / 1000000 >= 100) {
			last = now;
			if (scene)
				report();
		}
	}
	free(line);
	wait_for_live();
	wait_for_output();
	for (size_t i = 0; i < METERS; i++)
		quiet(&meters[i]);
	if (display) {
		obs_display_remove_draw_callback(display, draw, NULL);
		obs_display_destroy(display);
	}
	while (item_count)
		do_remove(&items[item_count - 1]);
	obs_set_output_source(0, NULL);
	obs_scene_release(scene);
	obs_shutdown();
	return 0;
}
