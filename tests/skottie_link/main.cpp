// Loads a Lottie text and draws one frame, to prove that a package links a
// program that uses Skottie. tools/check_skottie_link.py builds and runs it.
#include "include/core/SkCanvas.h"
#include "include/core/SkColor.h"
#include "include/core/SkImageInfo.h"
#include "include/core/SkSurface.h"
#include "modules/skottie/include/Skottie.h"

#include <cstdint>
#include <cstdio>

int main() {
    // A red square in the middle of 32 x 32 pixels, for two seconds.
    static constexpr char json[] = R"({
        "v":"5.5.2","fr":25,"ip":0,"op":50,"w":32,"h":32,"layers":[
        {"ty":4,"ip":0,"op":50,"st":0,"ks":{"p":{"a":0,"k":[16,16]}},"shapes":[
          {"ty":"rc","p":{"a":0,"k":[0,0]},"s":{"a":0,"k":[16,16]},"r":{"a":0,"k":0}},
          {"ty":"fl","c":{"a":0,"k":[1,0,0,1]},"o":{"a":0,"k":100}}]}]})";
    const auto animation = skottie::Animation::Builder().make(json, sizeof(json) - 1);
    if (!animation || animation->duration() != 2.0) {
        std::puts("The animation did not load");
        return 1;
    }
    if (skottie::Animation::Builder().make("{\"v\":", 5)) {
        std::puts("A damaged text loaded");
        return 1;
    }

    const auto info = SkImageInfo::Make(32, 32, kRGBA_8888_SkColorType, kPremul_SkAlphaType);
    const auto surface = SkSurfaces::Raster(info);
    if (!surface) {
        std::puts("No surface");
        return 1;
    }
    surface->getCanvas()->clear(SK_ColorBLUE);
    animation->seekFrame(10);
    animation->render(surface->getCanvas());

    uint8_t middle[4] = {}, corner[4] = {};
    const auto pixel = info.makeWH(1, 1);
    if (!surface->readPixels(pixel, middle, sizeof(middle), 16, 16) ||
        !surface->readPixels(pixel, corner, sizeof(corner), 2, 2)) {
        std::puts("No pixels");
        return 1;
    }
    const bool drawn = middle[0] == 255 && middle[2] == 0 && corner[0] == 0 && corner[2] == 255;
    std::puts(drawn ? "Skottie drew the expected frame" : "Skottie drew another frame");
    return drawn ? 0 : 1;
}
