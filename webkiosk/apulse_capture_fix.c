#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* PulseAudio's public source-info ABI through the driver field. apulse 0.1.13
 * incorrectly reports its sole ALSA capture source as a sink monitor. Chromium
 * excludes monitors from microphone enumeration and refuses to open the default
 * source. Correct only apulse's metadata while Chromium processes each callback. */
typedef struct pa_context pa_context;
typedef struct pa_operation pa_operation;
typedef struct { int format; uint32_t rate; uint8_t channels; } sample_spec;
typedef struct { uint8_t channels; int map[32]; } channel_map;
typedef struct { uint8_t channels; uint32_t values[32]; } volume;
typedef struct {
    const char *name;
    uint32_t index;
    const char *description;
    sample_spec sample_spec;
    channel_map channel_map;
    uint32_t owner_module;
    volume volume;
    int mute;
    uint32_t monitor_of_sink;
    const char *monitor_of_sink_name;
    uint64_t latency;
    const char *driver;
} source_prefix;
typedef void (*source_callback)(pa_context *, const void *, int, void *);
typedef struct { source_callback callback; void *userdata; } callback_data;

static void fix_source_info(pa_context *context, const void *raw, int eol, void *data)
{
    callback_data *call = data;
    source_prefix *info = (source_prefix *)raw;
    if (info && info->driver && strcmp(info->driver, "apulse") == 0 &&
        info->monitor_of_sink != UINT32_MAX) {
        uint32_t saved = info->monitor_of_sink;
        info->monitor_of_sink = UINT32_MAX;
        call->callback(context, raw, eol, call->userdata);
        info->monitor_of_sink = saved;
    } else {
        call->callback(context, raw, eol, call->userdata);
    }
    if (eol) free(call);
}

pa_operation *pa_context_get_source_info_list(pa_context *context, source_callback callback, void *userdata)
{
    typedef pa_operation *(*function)(pa_context *, source_callback, void *);
    function next = (function)dlsym(RTLD_NEXT, "pa_context_get_source_info_list");
    if (!next) return NULL;
    callback_data *data = malloc(sizeof(*data));
    if (!data) return NULL;
    *data = (callback_data){callback, userdata};
    pa_operation *operation = next(context, fix_source_info, data);
    if (!operation) free(data);
    return operation;
}

pa_operation *pa_context_get_source_info_by_name(pa_context *context, const char *name,
                                                  source_callback callback, void *userdata)
{
    typedef pa_operation *(*function)(pa_context *, const char *, source_callback, void *);
    function next = (function)dlsym(RTLD_NEXT, "pa_context_get_source_info_by_name");
    if (!next) return NULL;
    callback_data *data = malloc(sizeof(*data));
    if (!data) return NULL;
    *data = (callback_data){callback, userdata};
    pa_operation *operation = next(context, name, fix_source_info, data);
    if (!operation) free(data);
    return operation;
}
