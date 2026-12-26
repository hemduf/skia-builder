// Draws with Ganesh on Metal, asks ICU for the words of a Chinese text and draws a Lottie frame,
// to prove that an iOS package links with a program that uses these parts.
// tools/check_ios_package.py links it for each architecture of a package. It
// also runs, for example with `xcrun simctl spawn <device> <program>`.
#include "include/core/SkCanvas.h"
#include "include/core/SkColor.h"
#include "include/core/SkColorSpace.h"
#include "include/core/SkImageInfo.h"
#include "include/core/SkSurface.h"
#include "include/gpu/ganesh/GrDirectContext.h"
#include "include/gpu/ganesh/SkSurfaceGanesh.h"
#include "include/gpu/ganesh/mtl/GrMtlBackendContext.h"
#include "include/gpu/ganesh/mtl/GrMtlDirectContext.h"
#include "modules/jsonreader/SkJSONReader.h"
#include "modules/skottie/include/Skottie.h"
#include "modules/skunicode/include/SkUnicode.h"
#include "modules/skunicode/include/SkUnicode_icu.h"

#import <Metal/Metal.h>

#include <cstdint>
#include <cstdio>
#include <vector>

namespace {

int fail(const char* message) {
    std::puts(message);
    return 1;
}

}  // namespace

int main() {
    // A red square in the middle of 32 x 32 pixels, for two seconds.
    static constexpr char json[] = R"({
        "v":"5.5.2","fr":25,"ip":0,"op":50,"w":32,"h":32,"layers":[
        {"ty":4,"ip":0,"op":50,"st":0,"ks":{"p":{"a":0,"k":[16,16]}},"shapes":[
          {"ty":"rc","p":{"a":0,"k":[0,0]},"s":{"a":0,"k":[16,16]},"r":{"a":0,"k":0}},
          {"ty":"fl","c":{"a":0,"k":[1,0,0,1]},"o":{"a":0,"k":100}}]}]})";
    const skjson::DOM dom(json, sizeof(json) - 1);
    if (!dom.root().is<skjson::ObjectValue>()) return fail("The JSON reader read no object");
    const auto animation = skottie::Animation::Builder().make(json, sizeof(json) - 1);
    if (!animation) return fail("The animation did not load");

    const auto unicode = SkUnicodes::ICU::Make();
    if (!unicode) return fail("ICU did not start");
    // 你好 / ， / 世界, in bytes of UTF-8. Without the Chinese and Japanese
    // dictionary, or the rules that ask for it, a word ends after each character.
    static constexpr char text[] = "\xe4\xbd\xa0\xe5\xa5\xbd\xef\xbc\x8c\xe4\xb8\x96\xe7\x95\x8c";
    for (const char* locale : {"en", "zh", "ja"}) {
        const auto words = unicode->makeBreakIterator(locale, SkUnicode::BreakType::kWords);
        if (!words || !words->setText(text, sizeof(text) - 1)) return fail("ICU gave no words");
        std::vector<SkUnicode::Position> limits{words->first()};
        while (!words->isDone()) limits.push_back(words->next());
        if (limits != std::vector<SkUnicode::Position>{0, 6, 9, 15}) {
            return fail("ICU found other Chinese words");
        }
    }

    id<MTLDevice> device = MTLCreateSystemDefaultDevice();
    id<MTLCommandQueue> queue = [device newCommandQueue];
    if (!device || !queue) return fail("This system has no Metal device");
    GrMtlBackendContext backend;
    backend.fDevice.retain((__bridge GrMTLHandle)device);
    backend.fQueue.retain((__bridge GrMTLHandle)queue);
    const auto context = GrDirectContexts::MakeMetal(backend);
    if (!context) return fail("Ganesh made no Metal context");

    const auto info = SkImageInfo::Make(32, 32, kRGBA_8888_SkColorType, kPremul_SkAlphaType);
    const auto surface = SkSurfaces::RenderTarget(context.get(), skgpu::Budgeted::kNo, info);
    if (!surface) return fail("Ganesh made no Metal surface");
    surface->getCanvas()->clear(SK_ColorBLUE);
    animation->seekFrame(10);
    animation->render(surface->getCanvas());

    uint8_t middle[4] = {}, corner[4] = {};
    const auto pixel = info.makeWH(1, 1);
    if (!surface->readPixels(pixel, middle, sizeof(middle), 16, 16) ||
        !surface->readPixels(pixel, corner, sizeof(corner), 2, 2)) {
        return fail("No pixels");
    }
    const bool drawn = middle[0] == 255 && middle[2] == 0 && corner[0] == 0 && corner[2] == 255;
    std::puts(drawn ? "Ganesh Metal drew the expected frame" : "Ganesh Metal drew another frame");
    return drawn ? 0 : 1;
}
