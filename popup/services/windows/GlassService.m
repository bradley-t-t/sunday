// Node-API addon putting NSGlassEffectView (macOS 26) behind a transparent Electron window.
// Without it, MenuBarService.js falls back to the older vibrancy material.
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

// attach(getNativeWindowHandle(), radius in points): adds glass under the content, or updates the
// radius if already there. Returns whether the window has glass.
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

static napi_value Init(napi_env env, napi_value exports) {
  napi_property_descriptor props[] = {
      {"attach", NULL, Attach, NULL, NULL, NULL, napi_default, NULL},
  };
  napi_define_properties(env, exports, sizeof(props) / sizeof(props[0]), props);
  return exports;
}

NAPI_MODULE(NODE_GYP_MODULE_NAME, Init)
