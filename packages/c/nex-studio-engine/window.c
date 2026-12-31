/* The picture of a window for computers without a GPU.
 *
 * The window source of OBS needs a graphics driver with DRI3. Without one, such as in a virtual
 * machine, it stays black. This source copies the picture through shared memory instead: slower,
 * but it works everywhere. The engine uses it only when the one of OBS gives no picture.
 *
 * Copyright (C) 2026 NEX OS Project, GPL-3.0-or-later.
 */
#include <stdlib.h>
#include <sys/ipc.h>
#include <sys/shm.h>

#include <obs.h>
#include <xcb/composite.h>
#include <xcb/shm.h>

#include "window.h"

struct window {
	xcb_connection_t *x;
	xcb_window_t id;
	bool redirected;
	xcb_shm_seg_t segment;
	uint8_t *memory;
	size_t room;
	uint32_t width, height;
	gs_texture_t *texture;
};

static const char *get_name(void *unused)
{
	(void)unused;
	return "Window without GPU";
}

static void forget_memory(struct window *w)
{
	if (!w->memory)
		return;
	xcb_shm_detach(w->x, w->segment);
	xcb_flush(w->x);
	shmdt(w->memory);
	w->memory = NULL;
	w->room = 0;
}

static bool need_memory(struct window *w, size_t size)
{
	if (size <= w->room)
		return true;
	forget_memory(w);
	const int id = shmget(IPC_PRIVATE, size, IPC_CREAT | 0600);
	if (id < 0)
		return false;
	void *memory = shmat(id, NULL, 0);
	if (memory == (void *)-1) {
		shmctl(id, IPC_RMID, NULL);
		return false;
	}
	w->segment = xcb_generate_id(w->x);
	xcb_generic_error_t *e = xcb_request_check(w->x, xcb_shm_attach_checked(w->x, w->segment, (uint32_t)id, 0));
	shmctl(id, IPC_RMID, NULL); /* it goes away with the last program that uses it */
	if (e) {
		free(e);
		shmdt(memory);
		return false;
	}
	w->memory = memory;
	w->room = size;
	return true;
}

static void forget_picture(struct window *w)
{
	if (!w->texture)
		return;
	obs_enter_graphics();
	gs_texture_destroy(w->texture);
	obs_leave_graphics();
	w->texture = NULL;
}

static void update(void *data, obs_data_t *settings)
{
	struct window *w = data;
	/* The value of OBS: number, name and class, with line ends between them */
	const xcb_window_t id = (xcb_window_t)strtoul(obs_data_get_string(settings, "capture_window"), NULL, 10);
	if (id != w->id)
		w->redirected = false;
	w->id = id;
}

static void destroy(void *data)
{
	struct window *w = data;
	forget_picture(w);
	forget_memory(w);
	xcb_disconnect(w->x);
	bfree(w);
}

static void *create(obs_data_t *settings, obs_source_t *source)
{
	(void)source;
	struct window *w = bzalloc(sizeof(*w));
	w->x = xcb_connect(NULL, NULL);
	const xcb_query_extension_reply_t *shm = NULL, *composite = NULL;
	if (!xcb_connection_has_error(w->x)) {
		shm = xcb_get_extension_data(w->x, &xcb_shm_id);
		composite = xcb_get_extension_data(w->x, &xcb_composite_id);
	}
	if (!shm || !shm->present || !composite || !composite->present) {
		destroy(w);
		return NULL;
	}
	free(xcb_composite_query_version_reply(w->x, xcb_composite_query_version(w->x, 0, 4), NULL));
	update(w, settings);
	return w;
}

/* Copies the window into the shared memory. False while it is minimized or gone. */
static bool copy(struct window *w, uint32_t *width, uint32_t *height)
{
	xcb_get_window_attributes_reply_t *a = xcb_get_window_attributes_reply(w->x, xcb_get_window_attributes(w->x, w->id), NULL);
	const bool seen = a && a->map_state == XCB_MAP_STATE_VIEWABLE;
	free(a);
	xcb_get_geometry_reply_t *g = seen ? xcb_get_geometry_reply(w->x, xcb_get_geometry(w->x, w->id), NULL) : NULL;
	if (!g)
		return false;
	*width = g->width + 2U * g->border_width;
	*height = g->height + 2U * g->border_width;
	const bool known = g->depth == 24 || g->depth == 32;
	free(g);
	if (!known || !need_memory(w, (size_t)*width * *height * 4))
		return false;
	if (!w->redirected) {
		free(xcb_request_check(w->x, xcb_composite_redirect_window_checked(w->x, w->id, XCB_COMPOSITE_REDIRECT_AUTOMATIC)));
		w->redirected = true;
	}
	const xcb_pixmap_t pixmap = xcb_generate_id(w->x);
	xcb_generic_error_t *e = xcb_request_check(w->x, xcb_composite_name_window_pixmap_checked(w->x, w->id, pixmap));
	if (e) {
		free(e);
		return false;
	}
	/* When the size changed a moment ago, the server refuses, and the next frame is right again. */
	xcb_shm_get_image_reply_t *i = xcb_shm_get_image_reply(
		w->x, xcb_shm_get_image(w->x, pixmap, 0, 0, (uint16_t)*width, (uint16_t)*height, ~0U, XCB_IMAGE_FORMAT_Z_PIXMAP, w->segment, 0), NULL);
	xcb_free_pixmap(w->x, pixmap);
	xcb_flush(w->x);
	const bool good = i != NULL;
	free(i);
	return good;
}

static void tick(void *data, float seconds)
{
	(void)seconds;
	struct window *w = data;
	uint32_t width, height;
	if (!w->id || xcb_connection_has_error(w->x) || !copy(w, &width, &height))
		return; /* the last picture stays */
	if (width != w->width || height != w->height)
		forget_picture(w);
	w->width = width;
	w->height = height;
	obs_enter_graphics();
	if (!w->texture)
		w->texture = gs_texture_create(width, height, GS_BGRX, 1, NULL, GS_DYNAMIC);
	if (w->texture)
		gs_texture_set_image(w->texture, w->memory, width * 4, false);
	obs_leave_graphics();
}

static void render(void *data, gs_effect_t *unused)
{
	(void)unused;
	struct window *w = data;
	if (!w->texture)
		return;
	gs_effect_t *effect = obs_get_base_effect(OBS_EFFECT_OPAQUE);
	gs_effect_set_texture(gs_effect_get_param_by_name(effect, "image"), w->texture);
	while (gs_effect_loop(effect, "Draw"))
		gs_draw_sprite(w->texture, 0, 0, 0);
}

static uint32_t get_width(void *data)
{
	return ((struct window *)data)->width;
}

static uint32_t get_height(void *data)
{
	return ((struct window *)data)->height;
}

void register_window_source(void)
{
	static struct obs_source_info info = {
		.id = WINDOW_SOURCE,
		.type = OBS_SOURCE_TYPE_INPUT,
		.output_flags = OBS_SOURCE_VIDEO | OBS_SOURCE_CUSTOM_DRAW,
		.get_name = get_name,
		.create = create,
		.destroy = destroy,
		.update = update,
		.video_tick = tick,
		.video_render = render,
		.get_width = get_width,
		.get_height = get_height,
	};
	obs_register_source(&info);
}
