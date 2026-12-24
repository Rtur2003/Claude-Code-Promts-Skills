"""CSS color values to sRGB, WCAG contrast, and the nearest color that passes. Standard library only.

Matrices and transfer functions follow CSS Color 4 (https://www.w3.org/TR/css-color-4/#color-conversion-code),
luminance and ratio follow WCAG 2.2 (https://www.w3.org/TR/WCAG22/#dfn-relative-luminance).
A color is (red, green, blue, alpha) with every part between 0 and 1. Values outside sRGB are clipped, which
is what a screen without a wide gamut shows approximately.
"""

import math
import re

NAMED = dict(pair.split(":") for pair in """
aliceblue:f0f8ff antiquewhite:faebd7 aqua:00ffff aquamarine:7fffd4 azure:f0ffff beige:f5f5dc bisque:ffe4c4
black:000000 blanchedalmond:ffebcd blue:0000ff blueviolet:8a2be2 brown:a52a2a burlywood:deb887 cadetblue:5f9ea0
chartreuse:7fff00 chocolate:d2691e coral:ff7f50 cornflowerblue:6495ed cornsilk:fff8dc crimson:dc143c cyan:00ffff
darkblue:00008b darkcyan:008b8b darkgoldenrod:b8860b darkgray:a9a9a9 darkgreen:006400 darkgrey:a9a9a9 darkkhaki:bdb76b
darkmagenta:8b008b darkolivegreen:556b2f darkorange:ff8c00 darkorchid:9932cc darkred:8b0000 darksalmon:e9967a
darkseagreen:8fbc8f darkslateblue:483d8b darkslategray:2f4f4f darkslategrey:2f4f4f darkturquoise:00ced1
darkviolet:9400d3 deeppink:ff1493 deepskyblue:00bfff dimgray:696969 dimgrey:696969 dodgerblue:1e90ff firebrick:b22222
floralwhite:fffaf0 forestgreen:228b22 fuchsia:ff00ff gainsboro:dcdcdc ghostwhite:f8f8ff gold:ffd700 goldenrod:daa520
gray:808080 green:008000 greenyellow:adff2f grey:808080 honeydew:f0fff0 hotpink:ff69b4 indianred:cd5c5c indigo:4b0082
ivory:fffff0 khaki:f0e68c lavender:e6e6fa lavenderblush:fff0f5 lawngreen:7cfc00 lemonchiffon:fffacd lightblue:add8e6
lightcoral:f08080 lightcyan:e0ffff lightgoldenrodyellow:fafad2 lightgray:d3d3d3 lightgreen:90ee90 lightgrey:d3d3d3
lightpink:ffb6c1 lightsalmon:ffa07a lightseagreen:20b2aa lightskyblue:87cefa lightslategray:778899
lightslategrey:778899 lightsteelblue:b0c4de lightyellow:ffffe0 lime:00ff00 limegreen:32cd32 linen:faf0e6
magenta:ff00ff maroon:800000 mediumaquamarine:66cdaa mediumblue:0000cd mediumorchid:ba55d3 mediumpurple:9370db
mediumseagreen:3cb371 mediumslateblue:7b68ee mediumspringgreen:00fa9a mediumturquoise:48d1cc mediumvioletred:c71585
midnightblue:191970 mintcream:f5fffa mistyrose:ffe4e1 moccasin:ffe4b5 navajowhite:ffdead navy:000080 oldlace:fdf5e6
olive:808000 olivedrab:6b8e23 orange:ffa500 orangered:ff4500 orchid:da70d6 palegoldenrod:eee8aa palegreen:98fb98
paleturquoise:afeeee palevioletred:db7093 papayawhip:ffefd5 peachpuff:ffdab9 peru:cd853f pink:ffc0cb plum:dda0dd
powderblue:b0e0e6 purple:800080 rebeccapurple:663399 red:ff0000 rosybrown:bc8f8f royalblue:4169e1
saddlebrown:8b4513 salmon:fa8072 sandybrown:f4a460 seagreen:2e8b57 seashell:fff5ee sienna:a0522d silver:c0c0c0
skyblue:87ceeb slateblue:6a5acd slategray:708090 slategrey:708090 snow:fffafa springgreen:00ff7f
steelblue:4682b4 tan:d2b48c teal:008080 thistle:d8bfd8 tomato:ff6347 turquoise:40e0d0 violet:ee82ee wheat:f5deb3
white:ffffff whitesmoke:f5f5f5 yellow:ffff00 yellowgreen:9acd32
""".split())
KNOWN = re.compile(r"(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color|color-mix|light-dark)\(", re.I)
NUMBER = re.compile(r"([-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)(%|deg|rad|grad|turn)?\Z", re.I)


class Unknown(ValueError):
    """It is a color, but its value cannot be worked out from the file."""


def multiply(matrix, vector):
    return [sum(a * b for a, b in zip(row, vector)) for row in matrix]


def to_linear(value):
    sign, value = (-1 if value < 0 else 1), abs(value)
    return sign * (value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4)


def to_gamma(value):
    sign, value = (-1 if value < 0 else 1), abs(value)
    return sign * (12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055)


def clip(value):
    return min(1.0, max(0.0, value))


def from_xyz(xyz):
    """XYZ with a D65 white to sRGB with the usual transfer curve."""
    return [to_gamma(v) for v in multiply(((12831 / 3959, -329 / 214, -1974 / 3959), (-851781 / 878810, 1648619 / 878810, 36519 / 878810),
                                           (705 / 12673, -2585 / 12673, 705 / 667)), xyz)]


def srgb_to_oklab(rgb):
    xyz = multiply(((506752 / 1228815, 87881 / 245763, 12673 / 70218), (87098 / 409605, 175762 / 245763, 12673 / 175545),
                    (7918 / 409605, 87881 / 737289, 1001167 / 1053270)), [to_linear(v) for v in rgb])
    lms = multiply(((0.8190224379967030, 0.3619062600528904, -0.1288737815209879), (0.0329836539323885, 0.9292868615863434, 0.0361446663506424),
                    (0.0481771893596242, 0.2642395317527308, 0.6335478284694309)), xyz)
    return multiply(((0.2104542683093140, 0.7936177747023054, -0.0040720430116193), (1.9779985324311684, -2.4285922420485799, 0.4505937096174110),
                     (0.0259040424655478, 0.7827717124575296, -0.8086757549230774)), [math.copysign(abs(v) ** (1 / 3), v) for v in lms])


def oklab_to_srgb(lab):
    lms = multiply(((1, 0.3963377773761749, 0.2158037573099136), (1, -0.1055613458156586, -0.0638541728258133),
                    (1, -0.0894841775298119, -1.2914855480194092)), lab)
    return from_xyz(multiply(((1.2268798758459243, -0.5578149944602171, 0.2813910456659647), (-0.0405757452148008, 1.1122868032803170, -0.0717110580655164),
                              (-0.0763729366746601, -0.4214933324022432, 1.5869240198367816)), [v ** 3 for v in lms]))


def lab_to_srgb(lab):
    lightness, kappa, epsilon = lab[0], 24389 / 27, 216 / 24389
    y = (lightness + 16) / 116
    x, z = y + lab[1] / 500, y - lab[2] / 200
    xyz = (x ** 3 if x ** 3 > epsilon else (116 * x - 16) / kappa, y ** 3 if lightness > kappa * epsilon else lightness / kappa,
           z ** 3 if z ** 3 > epsilon else (116 * z - 16) / kappa)
    d50 = [v * w for v, w in zip(xyz, (0.3457 / 0.3585, 1.0, (1.0 - 0.3457 - 0.3585) / 0.3585))]
    return from_xyz(multiply(((0.955473421488075, -0.02309845494876471, 0.06325924320057072), (-0.0283697093338637, 1.0099953980813041, 0.021041441191917323),
                              (0.012314014864481998, -0.020507649298898964, 1.330365926242124)), d50))


def hsl_to_srgb(hue, saturation, lightness):
    def channel(n):
        k = (n + hue / 30) % 12
        return lightness - saturation * min(lightness, 1 - lightness) * max(-1, min(k - 3, 9 - k, 1))
    return [channel(0), channel(8), channel(4)]


def polar(lightness, chroma, hue):
    return [lightness, chroma * math.cos(math.radians(hue)), chroma * math.sin(math.radians(hue))]


def number(text, whole=1.0):
    """A component; `whole` is what 100% stands for."""
    if text.lower() == "none":
        return 0.0
    match = NUMBER.match(text)
    if not match:
        raise Unknown(text)
    value, unit = float(match.group(1)), (match.group(2) or "").lower()
    return value * whole / 100 if unit == "%" else value * {"rad": 180 / math.pi, "grad": 0.9, "turn": 360}.get(unit, 1)


def split(text):
    """Function arguments split at commas or spaces outside brackets."""
    parts, depth, current = [], 0, ""
    for char in text:
        if depth == 0 and char in ", \t\n/":
            if current:
                parts.append(current)
            current = ""
            if char == "/":
                parts.append("/")
            continue
        depth += (char == "(") - (char == ")")
        current += char
    return parts + [current] if current else parts


def mix(space, first, second):
    """color-mix() in srgb, oklab, or oklch; each side is (color, share or None)."""
    one, two = first[1], second[1]
    if one is None and two is None:
        one = two = 0.5
    one = 1 - two if one is None else one
    two = 1 - one if two is None else two
    total = one + two
    if total <= 0:
        raise Unknown("color-mix")
    fade, share = min(1.0, total), one / total
    a, b = first[0], second[0]
    alpha = a[3] * share + b[3] * (1 - share)
    if not alpha:
        return (0.0, 0.0, 0.0, 0.0)
    if space == "srgb":
        left, right = list(a[:3]), list(b[:3])
    else:
        left, right = srgb_to_oklab(a[:3]), srgb_to_oklab(b[:3])
    if space == "oklch":
        (c1, h1), (c2, h2) = ((math.hypot(v[1], v[2]), math.degrees(math.atan2(v[2], v[1])) % 360) for v in (left, right))
        h1, h2 = h2 if c1 < 4e-6 or not a[3] else h1, h1 if c2 < 4e-6 or not b[3] else h2  # a gray has no hue of its own
        turn = (h2 - h1 + 180) % 360 - 180
        chroma = (c1 * a[3] * share + c2 * b[3] * (1 - share)) / alpha
        lightness = (left[0] * a[3] * share + right[0] * b[3] * (1 - share)) / alpha
        rgb = oklab_to_srgb(polar(lightness, chroma, h1 + turn * (1 - share)))
    else:
        mixed = [(p * a[3] * share + q * b[3] * (1 - share)) / alpha for p, q in zip(left, right)]
        rgb = mixed if space == "srgb" else oklab_to_srgb(mixed)
    return (*[clip(v) for v in rgb], alpha * fade)


def parse(text, dark=False):
    """(r, g, b, a), or None when the text is not a color at all. Raises Unknown for a color that depends on
    something else, such as currentColor, calc(), or relative color syntax."""
    text = text.strip()
    low = text.lower()
    if low in NAMED:
        low = text = "#" + NAMED[low]
    if low == "transparent":
        return (0.0, 0.0, 0.0, 0.0)
    if low in ("currentcolor", "canvas", "canvastext", "buttonface", "buttontext", "highlight", "highlighttext", "graytext", "linktext", "accentcolor"):
        raise Unknown(text)
    if re.fullmatch(r"#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})", low):
        digits = low[1:] if len(low) > 5 else "".join(c * 2 for c in low[1:])
        values = [int(digits[i:i + 2], 16) / 255 for i in range(0, len(digits), 2)]
        return (*values[:3], values[3] if len(values) == 4 else 1.0)
    match = re.fullmatch(r"([a-z-]+)\((.*)\)", low, re.S)
    if not match or not KNOWN.match(low):
        return None
    name, inner = match.groups()
    if "var(" in inner or "calc(" in inner or re.match(r"\s*from\s", inner):
        raise Unknown(text)
    if name in ("light-dark", "color-mix"):
        from css_rules import split_top
        parts = split_top(inner)
        if name == "light-dark":
            if len(parts) != 2:
                raise Unknown(text)
            return parse(parts[1 if dark else 0], dark)
        space = re.fullmatch(r"in\s+(srgb|oklab|oklch)(?:\s+shorter\s+hue)?", parts[0])
        if len(parts) != 3 or not space:
            raise Unknown(text)
        sides = []
        for part in parts[1:]:
            share = re.search(r"(?:^|\s)([\d.]+)%(?=\s|$)", re.sub(r"\([^()]*(?:\([^()]*\)[^()]*)*\)", lambda m: "x" * len(m.group()), part))
            color = (part[:share.start()] + part[share.end():]).strip() if share else part
            value = parse(color, dark)
            if value is None:
                raise Unknown(text)
            sides.append((value, float(share.group(1)) / 100 if share else None))
        return mix(space.group(1), *sides)
    parts = split(inner)
    alpha = 1.0
    if "/" in parts:
        if parts.index("/") != len(parts) - 2:
            raise Unknown(text)
        alpha, parts = clip(number(parts[-1])), parts[:-2]
    elif len(parts) == 4 and name != "color":
        alpha, parts = clip(number(parts[-1])), parts[:-1]
    if name == "color":
        if len(parts) != 4 or parts[0] not in ("srgb", "display-p3", "srgb-linear"):
            raise Unknown(text)
        values = [number(p) for p in parts[1:]]
        if parts[0] == "display-p3":
            values = from_xyz(multiply(((608311 / 1250200, 189793 / 714400, 198249 / 1000160), (35783 / 156275, 247089 / 357200, 198249 / 2500400),
                                        (0, 32229 / 714400, 5220557 / 5000800)), [to_linear(v) for v in values]))
        elif parts[0] == "srgb-linear":
            values = [to_gamma(v) for v in values]
    elif len(parts) != 3:
        raise Unknown(text)
    elif name in ("rgb", "rgba"):
        values = [number(p, 255) / 255 for p in parts]
    elif name in ("hsl", "hsla"):
        values = hsl_to_srgb(number(parts[0]) % 360, clip(number(parts[1], 100) / 100), clip(number(parts[2], 100) / 100))
    elif name == "hwb":
        white, black = number(parts[1], 100) / 100, number(parts[2], 100) / 100
        values = [white / (white + black)] * 3 if white + black >= 1 else [v * (1 - white - black) + white for v in hsl_to_srgb(number(parts[0]) % 360, 1, 0.5)]
    elif name == "oklab":
        values = oklab_to_srgb([clip(number(parts[0])), number(parts[1], 0.4), number(parts[2], 0.4)])
    elif name == "oklch":
        values = oklab_to_srgb(polar(clip(number(parts[0])), max(0, number(parts[1], 0.4)), number(parts[2])))
    elif name == "lab":
        values = lab_to_srgb([min(100, max(0, number(parts[0], 100))), number(parts[1], 125), number(parts[2], 125)])
    else:
        values = lab_to_srgb(polar(min(100, max(0, number(parts[0], 100))), max(0, number(parts[1], 150)), number(parts[2])))
    return (*[clip(v) for v in values], alpha)


def over(top, bottom):
    """The opaque color that shows when `top` lies on the opaque `bottom`."""
    return (*[t * top[3] + b * (1 - top[3]) for t, b in zip(top[:3], bottom[:3])], 1.0)


def luminance(color):
    return sum(w * to_linear(v) for w, v in zip((0.2126, 0.7152, 0.0722), color[:3]))


def contrast(one, two):
    high, low = sorted((luminance(one), luminance(two)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def hexadecimal(color):
    return "#" + "".join(f"{round(clip(v) * 255):02x}" for v in color[:3])


def srgb_to_hsl(rgb):
    high, low = max(rgb), min(rgb)
    light, spread = (high + low) / 2, high - low
    if not spread:
        return 0.0, 0.0, light * 100
    red, green, blue = rgb
    hue = ((green - blue) / spread % 6 if high == red else (blue - red) / spread + 2 if high == green else (red - green) / spread + 4) * 60
    return hue, 100 * spread / (1 - abs(2 * light - 1)), light * 100


def written_like(rgb, sample=""):
    """The color in the notation of the sample: oklch(...), hsl(...), bare channels as shadcn/ui wrote them, or hex."""
    sample = sample.strip().lower()
    if sample.startswith("oklch("):
        light, a, b = srgb_to_oklab(rgb)
        chroma = math.hypot(a, b)
        return f"oklch({light:.3f} {chroma:.3f} {math.degrees(math.atan2(b, a)) % 360:.1f})" if chroma >= 0.0005 else f"oklch({light:.3f} 0 0)"
    if sample.startswith("hsl") or re.match(r"[\d.]+(?:deg)?\s+[\d.]+%\s+[\d.]+%", sample):
        hue, strength, light = srgb_to_hsl(rgb)
        text = f"{round(hue, 1):g} {round(strength, 1):g}% {round(light, 1):g}%" if strength >= 0.5 else f"0 0% {round(light, 1):g}%"
        return f"hsl({text})" if sample.startswith("hsl") else text
    return hexadecimal(rgb)


def nearest(color, background, wanted, sample=""):
    """(text, lightness moved): the color with the same hue whose lightness changes least and that reaches the
    wanted ratio after rounding, in the notation of the sample. ("", 9) when none does."""
    lightness, a, b = srgb_to_oklab(color[:3])
    for step in range(1, 201):
        for direction in (-1, 1):
            moved = lightness + direction * step / 200
            if 0 <= moved <= 1:
                keep = min(1.0, moved / lightness if direction < 0 and lightness else 1.0, (1 - moved) / (1 - lightness) if direction > 0 and lightness < 1 else 1.0)
                rgb = [clip(v) for v in oklab_to_srgb([moved, a * keep ** 0.5, b * keep ** 0.5])]
                if contrast(rgb, background) < wanted:
                    continue
                text = written_like(rgb, sample)
                back = parse(text if "(" in text or text[0] == "#" else f"hsl({text})")
                if contrast(back, background) >= wanted:
                    return text, step / 200
    return "", 9
