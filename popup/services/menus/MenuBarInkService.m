// Node-API addon: whether the Mac's menu bar is dark, which goes by the wallpaper and not by the
// system's light or dark, so the mark is drawn in the ink that shows on it.
#import <AppKit/AppKit.h>
#include <node_api.h>

// dark(): true or false, or null when this app has no mark in the menu bar yet.
static napi_value Dark(napi_env env, napi_callback_info info) {
  napi_value result;
  napi_get_null(env, &result);
  Class bar = NSClassFromString(@"NSStatusBarWindow");
  for (NSWindow *window in NSApp.windows) {
    if (!bar || ![window isKindOfClass:bar]) continue;
    NSAppearance *look = window.contentView ? window.contentView.effectiveAppearance : window.effectiveAppearance;
    NSString *best = [look bestMatchFromAppearancesWithNames:@[
      NSAppearanceNameAqua, NSAppearanceNameDarkAqua, NSAppearanceNameVibrantLight, NSAppearanceNameVibrantDark]];
    bool dark = [best isEqualToString:NSAppearanceNameDarkAqua] || [best isEqualToString:NSAppearanceNameVibrantDark];
    napi_get_boolean(env, dark, &result);
    return result;
  }
  return result;
}

static napi_value Init(napi_env env, napi_value exports) {
  napi_property_descriptor props[] = {
      {"dark", NULL, Dark, NULL, NULL, NULL, napi_default, NULL},
  };
  napi_define_properties(env, exports, sizeof(props) / sizeof(props[0]), props);
  return exports;
}

NAPI_MODULE(NODE_GYP_MODULE_NAME, Init)
