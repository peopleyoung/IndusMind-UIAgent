import argparse
import os
import numpy as np
import cv2


FOLDER_SPECS = {
    "weld_surface_soft_data_input": {
        "shape": (1600, 2000),
        "bg": 85,
        "dark_field": False,
        "blob_sizes": [216, 218, 214],       # areas 46656 / 47524 / 45796 in [45000, 50000]
        "oversize_blob": 245,                # 60025 > max_area 50000 (should be filtered)
        "speck_size": 60,                    # 3600 < min_area 45000
    },
    "crown_surface_soft_data_input": {
        "shape": (1800, 2200),
        "bg": 85,
        "dark_field": False,
        "blob_sizes": [400, 430, 460],       # 160000 / 184900 / 211600 in [150000, 250000]
        "oversize_blob": 530,                # 280900 > max_area 250000
        "speck_size": 150,                   # 22500 < min_area 150000
    },
    "outer_cylindrical_surface_A_test": {
        "shape": (1500, 2000),
        "bg": 2,
        "dark_field": True,                  # min_area=0 -> every white blob counts, so bg must stay <= otsu threshold
        "blob_sizes": [110, 130, 95],        # any size counts (min_area=0)
        "oversize_blob": None,
        "speck_size": 12,
    },
}


def make_background(h, w, spec, rng):
    bg = spec["bg"]
    if spec["dark_field"]:
        return np.zeros((h, w), np.uint8)

    img = np.full((h, w), bg, np.uint8)
    # stator-like dark geometry kept in a narrow [bg-16, bg] band so Otsu always separates at ~bg
    cy, cx = h // 2, w // 2
    cv2.circle(img, (cx, cy), int(min(h, w) * 0.46), bg - 6, thickness=18)
    cv2.circle(img, (cx, cy), int(min(h, w) * 0.25), bg - 14, thickness=-1)  # center bore
    cv2.circle(img, (cx, cy), int(min(h, w) * 0.26), bg - 4, thickness=6)
    n_slots = 36
    r0, r1 = int(min(h, w) * 0.30), int(min(h, w) * 0.43)
    for i in range(n_slots):
        ang = 2 * np.pi * i / n_slots
        x0, y0 = int(cx + r0 * np.cos(ang)), int(cy + r0 * np.sin(ang))
        x1, y1 = int(cx + r1 * np.cos(ang)), int(cy + r1 * np.sin(ang))
        cv2.line(img, (x0, y0), (x1, y1), bg - 8, thickness=14)
    noise = rng.choice([-2, -1, 0], size=(h, w)).astype(np.int16)
    return np.clip(img.astype(np.int16) + noise, 0, bg).astype(np.uint8)


def draw_blob(img, cx, cy, size, gray, angle_deg=0):
    patch = np.zeros((size * 3, size * 3), np.uint8)
    c = size * 3 // 2
    cv2.rectangle(patch, (c - size // 2, c - size // 2), (c + size // 2 - 1, c + size // 2 - 1), gray, -1)
    M = cv2.getRotationMatrix2D((c, c), angle_deg, 1.0)
    rotated = cv2.warpAffine(patch, M, (size * 3, size * 3), flags=cv2.INTER_NEAREST)
    # crop exact non-zero bounding box so area is preserved
    ys, xs = np.where(rotated > 0)
    sub = rotated[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    bh, bw = sub.shape
    h, w = img.shape[:2]
    cy = min(max(cy, bh // 2 + 2), h - bh // 2 - 2)
    cx = min(max(cx, bw // 2 + 2), w - bw // 2 - 2)
    y0, x0 = cy - bh // 2, cx - bw // 2
    roi = img[y0:y0 + bh, x0:x0 + bw]
    mask = sub > 0
    roi[mask] = sub[mask]


def measure_region_count(img, spec, min_area, max_area):
    t, bw = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    n, labels, stats, _ = cv2.connectedComponentsWithStats(bw, connectivity=8)
    count = 0
    for i in range(1, n):
        area = int(stats[i, cv2.CC_STAT_AREA])
        if min_area <= area <= max_area:
            count += 1
    return count, int(t)


def generate_folder(out_root, folder_name, spec, seed):
    folder = os.path.join(out_root, folder_name)
    os.makedirs(folder, exist_ok=True)
    for f in os.listdir(folder):
        if f.lower().endswith((".png", ".bmp", ".jpg")):
            os.remove(os.path.join(folder, f))

    rng = np.random.RandomState(seed)
    h, w = spec["shape"]
    min_area = {"weld_surface_soft_data_input": 45000,
                "crown_surface_soft_data_input": 150000}.get(folder_name, 0)
    max_area = {"weld_surface_soft_data_input": 50000,
                "crown_surface_soft_data_input": 250000}.get(folder_name, 4294967295)

    manifest = []
    # 6 OK + 6 NG, named with OK/NG prefix for convenient browsing (sorted order mixed OK/NG)
    plan = []
    for i in range(12):
        expected = 0 if i % 2 == 0 else (1 + (i // 2) % 3)
        plan.append((i, expected))

    for i, expected in plan:
        img = make_background(h, w, spec, rng)
        gray_hi = 220
        if expected == 0:
            # distractors: small specks below min_area, plus one oversize blob above max_area (if filtered)
            draw_blob(img, int(w * 0.12), int(h * 0.12), spec["speck_size"], gray_hi, 15)
            draw_blob(img, int(w * 0.86), int(h * 0.85), spec["speck_size"] + 20, gray_hi, 0)
            if spec["oversize_blob"] and folder_name != "outer_cylindrical_surface_A_test":
                draw_blob(img, int(w * 0.85), int(h * 0.18), spec["oversize_blob"], gray_hi - 15, 20)
            if folder_name == "outer_cylindrical_surface_A_test":
                # outer has min_area=0 so any speck would count; use clean background only
                img = make_background(h, w, spec, rng)
        else:
            grid_positions = [(0.22, 0.32), (0.52, 0.32), (0.80, 0.32),
                              (0.22, 0.68), (0.52, 0.68), (0.80, 0.68)]
            for k in range(expected):
                size = spec["blob_sizes"][k % len(spec["blob_sizes"])]
                gx, gy = grid_positions[k % len(grid_positions)]
                draw_blob(img, int(w * gx), int(h * gy), size, gray_hi - k * 5, angle_deg=5 * (k + 1))

        # draw small visual-only index marker in dark tone (below threshold)
        cv2.putText(img, f"{folder_name[:12]} #{i:02d} expect={expected}", (30, h - 40),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.5, max(0, spec["bg"] - 25), 3, cv2.LINE_AA)

        count, otsu_t = measure_region_count(img, spec, min_area, max_area)
        if folder_name != "outer_cylindrical_surface_A_test" and count != expected:
            raise RuntimeError(f"{folder_name} #{i}: expected {expected} regions, measured {count} (otsu={otsu_t})")
        if folder_name == "outer_cylindrical_surface_A_test" and expected == 0 and count != 0:
            raise RuntimeError(f"outer OK image #{i} measured {count} white regions (otsu={otsu_t})")

        label = "OK" if count == 0 else "NG"
        fname = f"{label}_{i:02d}_regions{count}.png"
        cv2.imwrite(os.path.join(folder, fname), img)
        manifest.append({"file": fname, "expected_count": expected, "measured_count": count, "otsu_threshold": otsu_t})

    return folder, manifest


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic stator images for the improject sample")
    parser.add_argument("--out", default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                                     "testdata", "images"))
    args = parser.parse_args()
    os.makedirs(args.out, exist_ok=True)
    for idx, (folder_name, spec) in enumerate(FOLDER_SPECS.items()):
        folder, items = generate_folder(args.out, folder_name, spec, seed=20261225 + idx)
        counts = [it["measured_count"] for it in items]
        print(f"{folder_name}: {len(items)} images -> {folder}")
        print(f"  region counts per sorted index: {counts}")


if __name__ == "__main__":
    main()
