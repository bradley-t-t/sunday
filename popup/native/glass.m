// Puts macOS's own Liquid Glass (NSGlassEffectView, macOS 26) behind a transparent Electron window,
// so the menu bar panel, the app window and the live caption are real glass rather than a picture
// of it. The web page draws on top with a clear background. main.js loads this as a Node-API addon
// and falls back to the older vibrancy material when it isn't there.
#import <AppKit/AppKit.h>
#import <objc/runtime.h>
#include <node_api.h>

static char kGlass;

static NSView *ViewFrom(napi_env env, napi_value value) {
  void *data = NULL;
  size_t length = 0;
  if (napi_get_buffer_info(env, value, &data, &length) != napi_ok || length < sizeof(void *)) return nil;
  return (__bridge NSView *)(*(void **)data);
}

static double Number(napi_env env, napi_value value, double fallback) {
  double out = fallback;
  if (value && napi_get_value_double(env, value, &out) != napi_ok) out = fallback;
  return out;
}

static napi_value Bool(napi_env env, bool on) {
  napi_value result;
  napi_get_boolean(env, on, &result);
  return result;
}

// attach(handle, radius): the window behind `handle` (getNativeWindowHandle()) gets a glass view
// under its content, `radius` points round at the corners. Again on the same window, only the
// radius changes. Returns whether the window has glass now.
static napi_value Attach(napi_env env, napi_callback_info info) {
  size_t argc = 2;
  napi_value argv[2] = {NULL, NULL};
  napi_get_cb_info(env, info, &argc, argv, NULL, NULL);
  if (argc < 1) return Bool(env, false);
  NSView *view = ViewFrom(env, argv[0]);
  double radius = Number(env, argc > 1 ? argv[1] : NULL, 18);
  NSWindow *window = view.window;
  Class glassClass = NSClassFromString(@"NSGlassEffectView");
  if (!window || !glassClass) return Bool(env, false);
  NSView *glass = objc_getAssociatedObject(window, &kGlass);
  if (!glass) {
    NSView *content = window.contentView;
    NSView *frame = content.superview;
    glass = [[glassClass alloc] initWithFrame:frame ? content.frame : content.bounds];
    glass.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
    if (frame) [frame addSubview:glass positioned:NSWindowBelow relativeTo:content];
    else [content addSubview:glass positioned:NSWindowBelow relativeTo:nil];
    objc_setAssociatedObject(window, &kGlass, glass, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
  }
  if ([glass respondsToSelector:@selector(setCornerRadius:)]) [(id)glass setCornerRadius:radius];
  window.opaque = NO;
  window.backgroundColor = NSColor.clearColor;
  [window invalidateShadow];
  return Bool(env, true);
}

// shadow(handle): the window works its shadow out again from what is drawn, after a resize.
static napi_value Shadow(napi_env env, napi_callback_info info) {
  size_t argc = 1;
  napi_value argv[1] = {NULL};
  napi_get_cb_info(env, info, &argc, argv, NULL, NULL);
  NSWindow *window = argc ? ViewFrom(env, argv[0]).window : nil;
  [window invalidateShadow];
  return Bool(env, window != nil);
}

static napi_value Init(napi_env env, napi_value exports) {
  napi_property_descriptor props[] = {
      {"attach", NULL, Attach, NULL, NULL, NULL, napi_default, NULL},
      {"shadow", NULL, Shadow, NULL, NULL, NULL, napi_default, NULL},
  };
  napi_define_properties(env, exports, sizeof(props) / sizeof(props[0]), props);
  return exports;
}

NAPI_MODULE(NODE_GYP_MODULE_NAME, Init)
