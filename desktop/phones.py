"""How a phone looks from the front, by make and model, so the window draws the phone you actually hold:
the camera cut-out (Dynamic Island, notch, punch-hole centred or at the left, waterdrop, or none with a Home
button), how round the corners are, and which buttons sit on which side.

Sizes are fractions of the phone's height; corners of its width. Kept to what shows at a glance: drawn shapes,
no product pictures."""
import re
import sys

# (top, length) of each key down the side
IPHONE_LEFT = [(0.165, 0.045), (0.235, 0.075), (0.325, 0.075)]  # mute switch or Action button, volume up, down
IPHONE_RIGHT = [(0.25, 0.115)]  # side button
CAMERA_CONTROL = (0.56, 0.065)  # iPhone 16 and 17, under the side button
POWER_THEN_VOLUME = [(0.205, 0.07), (0.31, 0.155)]  # Pixel
VOLUME_THEN_POWER = [(0.215, 0.145), (0.40, 0.075)]  # Samsung, Motorola, Xiaomi and most others

DEFAULT = {"family": "android", "cut": "hole", "corner": 0.145, "left": [], "right": VOLUME_THEN_POWER,
           "home": False, "rim": "#3a3d42", "ratio": 20 / 9}


def iphone_from_id(ident):
    """'iPhone15,2' (what iOS reports) → a rough marketing generation number, or None."""
    m = re.fullmatch(r"iphone(\d+),(\d+)", ident)
    if not m:
        return None
    major, minor = int(m.group(1)), int(m.group(2))
    # SE models share majors with others: 12,8 = SE (2nd), 14,6 = SE (3rd)
    if (major, minor) in ((12, 8), (14, 6)):
        return "se"
    if major == 17 and minor == 5:
        return "16e"
    return {10: "x", 11: "xs", 12: "11", 13: "12", 14: "13", 15: "14pro" if minor in (2, 3) else "14",
            16: "15pro" if minor in (1, 2) else "15", 17: "16", 18: "17"}.get(major)


def iphone(model):
    """The iPhone's front: island, notch or Home button; Action button and Camera Control where they exist."""
    gen = iphone_from_id(model.replace(" ", ""))
    if gen is None:
        m = re.search(r"iphone\s*(se|x[sr]?|\d+e?)\s*(pro|plus|max|mini|air)?", model)
        if not m:
            gen = "16"
        elif m.group(1) == "se":
            gen = "se"
        else:
            gen = m.group(1) + ("pro" if m.group(2) == "pro" else "")
    if model.startswith("iphone air") or model == "iphone air":
        gen = "17"
    d = {**DEFAULT, "family": "iphone", "corner": 0.17, "left": IPHONE_LEFT, "right": IPHONE_RIGHT,
         "rim": "#8b8d92", "ratio": 19.5 / 9}
    if gen == "se":
        return {**d, "cut": "none", "home": True, "corner": 0.13, "ratio": 16 / 9}
    num = int(re.match(r"\d+", gen).group()) if re.match(r"\d+", gen) else 10  # x, xs, xr: the 10th
    pro = gen.endswith("pro")
    island = num >= 15 or (num == 14 and pro)
    if gen == "16e":
        island = False
    d["cut"] = "island" if island else "notch"
    if num >= 16 and gen != "16e":
        d["right"] = IPHONE_RIGHT + [CAMERA_CONTROL]
    return d


def samsung(model):
    code = re.search(r"sm-([a-z])(\d)(\d)?", model)
    d = {**DEFAULT, "family": "galaxy", "corner": 0.12, "rim": "#2e3034"}
    if code:
        series, first = code.group(1), code.group(2)
        if re.search(r"sm-s9\d8|sm-g998", model):
            d["corner"] = 0.05  # the Ultras (S21–S25 Ultra) are nearly square
        if series == "a" and first in ("0", "1"):
            d["cut"] = "waterdrop"  # the cheapest A models: a waterdrop notch
        if series == "f":
            d["family"] = "fold" if first == "9" else "flip"
    elif "ultra" in model:
        d["corner"] = 0.05
    return d


def design(maker, model):
    """The front of the phone named by its maker and model (Android's Build.MANUFACTURER and Build.MODEL, or
    a name like 'Google Pixel 8'); unknown phones get a plain modern Android front."""
    mk, md = (maker or "").strip().lower(), (model or "").strip().lower()
    if not mk and md:  # one name, e.g. "Samsung SM-S918B": its first word is often the maker
        mk = md.split()[0]
    if mk == "apple" or md.startswith("iphone"):
        return iphone(md)
    if mk == "google" or md.startswith("pixel"):
        return {**DEFAULT, "family": "pixel", "corner": 0.16, "right": POWER_THEN_VOLUME, "rim": "#4a4c50"}
    if mk == "samsung" or md.startswith("sm-") or md.startswith("galaxy"):
        return samsung(md)
    if mk == "motorola" or md.startswith("moto"):
        edge = "edge" in md
        return {**DEFAULT, "family": "moto", "corner": 0.17 if edge else 0.13, "rim": "#34363a"}
    if mk == "oneplus":
        left_hole = bool(re.search(r"oneplus (8|9|10|11|12)\b|cph2(4|5[0-8])", md))  # older ones: camera at the left
        return {**DEFAULT, "family": "oneplus", "cut": "hole-left" if left_hole else "hole", "corner": 0.15,
                "left": [(0.20, 0.055)], "right": VOLUME_THEN_POWER, "rim": "#3b3c40"}
    if mk == "nothing":
        left_hole = bool(re.search(r"phone \(?[12]\)?$|^a06[35]$", md))
        return {**DEFAULT, "family": "nothing", "cut": "hole-left" if left_hole else "hole", "corner": 0.14,
                "left": [(0.24, 0.15)], "right": [(0.30, 0.08)], "rim": "#c9c9c9"}
    if mk in ("xiaomi", "redmi", "poco"):
        return {**DEFAULT, "family": "xiaomi", "corner": 0.14}
    return dict(DEFAULT)


def selftest():
    assert design("Apple", "iPhone 15 Pro")["cut"] == "island"
    assert design("Apple", "iPhone15,2")["cut"] == "island"  # 14 Pro, by its identifier
    assert design("Apple", "iPhone14,7")["cut"] == "notch"  # 14
    assert design("Apple", "iPhone 13 mini")["cut"] == "notch"
    assert design("Apple", "iPhone X")["cut"] == "notch"
    assert design("Apple", "iPhone 14 Pro Max")["cut"] == "island"
    assert design("Apple", "iPhone 14 Plus")["cut"] == "notch"
    se = design("Apple", "iPhone SE")
    assert se["home"] and se["cut"] == "none" and design("Apple", "iPhone14,6")["home"]
    assert CAMERA_CONTROL in design("Apple", "iPhone 16")["right"] and CAMERA_CONTROL not in design("Apple", "iPhone 15")["right"]
    assert design("Apple", "iPhone 16e")["cut"] == "notch" and design("Apple", "iPhone17,5")["cut"] == "notch"
    assert design("Google", "Pixel 8 Pro")["right"] == POWER_THEN_VOLUME
    assert design("", "Google Pixel 8")["family"] == "pixel"  # from the paired name alone
    assert design("samsung", "SM-S928B")["corner"] == 0.05  # S24 Ultra: square corners
    assert design("samsung", "SM-S921B")["corner"] == 0.12  # S24
    assert design("samsung", "SM-A057F")["cut"] == "waterdrop"
    assert design("samsung", "SM-A556B")["cut"] == "hole"
    assert design("samsung", "SM-F956B")["family"] == "fold" and design("samsung", "SM-F741B")["family"] == "flip"
    assert design("", "Samsung SM-S918B")["family"] == "galaxy"
    assert design("motorola", "motorola edge 50 pro")["corner"] > design("motorola", "moto g84 5G")["corner"]
    assert design("OnePlus", "CPH2581")["cut"] == "hole-left" and design("OnePlus", "CPH2653")["cut"] == "hole"
    assert design("Nothing", "A063")["cut"] == "hole-left"
    assert design("Fairphone", "FP5") == DEFAULT
    print("phones selftest ok")


if __name__ == "__main__" and sys.argv[1:] == ["--selftest"]:
    selftest()
