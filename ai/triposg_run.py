"""Image -> 3D shape with TripoSG (MIT), for one garment/part image on a plain background.

Runs with TripoSG's own Windows venv. Background is removed by flood-filling from the image border
(no RMBG model, whose licence restricts commercial use), and the mesh is extracted with the
hierarchical marching-cubes path so the optional `diso` CUDA extension is not needed.

  python triposg_run.py --image robe.png --out robe.glb [--seed 42 --steps 50 --faces 60000]
"""
import argparse, json, os, sys, urllib.request

TRIPOSG = r'C:\Users\aaewo\AI\TripoSG'
sys.path.insert(0, TRIPOSG)
sys.path.insert(0, os.path.join(TRIPOSG, 'scripts'))

import cv2
import numpy as np


def free_comfy_vram():
    try:
        req = urllib.request.Request('http://127.0.0.1:8188/free', data=json.dumps({'unload_models': True, 'free_memory': True}).encode(),
                                     headers={'Content-Type': 'application/json'})
        urllib.request.urlopen(req, timeout=10)
    except Exception:
        pass


def matte(path, out_path, tol=14):
    img = cv2.imread(path, cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    mask = np.zeros((h + 2, w + 2), np.uint8)
    flags = 4 | cv2.FLOODFILL_MASK_ONLY | cv2.FLOODFILL_FIXED_RANGE | (255 << 8)
    for x, y in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1), (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2)):
        if mask[y + 1, x + 1] == 0:
            cv2.floodFill(img, mask, (x, y), 0, (tol,) * 3, (tol,) * 3, flags)
    bg = mask[1:-1, 1:-1] > 0
    alpha = np.where(bg, 0, 255).astype(np.uint8)
    alpha = cv2.morphologyEx(alpha, cv2.MORPH_OPEN, np.ones((5, 5), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats((alpha > 0).astype(np.uint8))
    if n > 1:                                   # keep the largest object only
        keep = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        alpha = np.where(lab == keep, 255, 0).astype(np.uint8)
    alpha = cv2.GaussianBlur(alpha, (3, 3), 0)
    cv2.imwrite(out_path, np.dstack([img, alpha]))
    return float((alpha > 127).mean())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--image', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--seed', type=int, default=42)
    ap.add_argument('--steps', type=int, default=50)
    ap.add_argument('--guidance', type=float, default=7.0)
    ap.add_argument('--faces', type=int, default=-1)
    ap.add_argument('--tol', type=int, default=14)
    a = ap.parse_args()

    rgba = os.path.splitext(a.out)[0] + '_rgba.png'
    cover = matte(a.image, rgba, a.tol)
    print(f'matte: {cover:.1%} of the image is object -> {rgba}')

    import torch, trimesh
    from triposg.pipelines.pipeline_triposg import TripoSGPipeline
    from image_process import prepare_image
    from inference_triposg import simplify_mesh

    import importlib
    idx = json.load(open(os.path.join(TRIPOSG, 'pretrained_weights', 'TripoSG', 'model_index.json')))
    for comp in idx.values():               # newer diffusers only loads repo modules that are already imported
        if isinstance(comp, list) and comp and isinstance(comp[0], str) and comp[0].startswith('triposg'):
            importlib.import_module(comp[0])
    free_comfy_vram()
    pipe = TripoSGPipeline.from_pretrained(os.path.join(TRIPOSG, 'pretrained_weights', 'TripoSG')).to('cuda', torch.float16)
    img = prepare_image(rgba, bg_color=np.array([1.0, 1.0, 1.0]), rmbg_net=None)
    with torch.no_grad():
        out = pipe(image=img, generator=torch.Generator(device='cuda').manual_seed(a.seed),
                   num_inference_steps=a.steps, guidance_scale=a.guidance, use_flash_decoder=False).samples[0]
    mesh = trimesh.Trimesh(out[0].astype(np.float32), np.ascontiguousarray(out[1]))
    if a.faces > 0:
        mesh = simplify_mesh(mesh, a.faces)
    mesh.export(a.out)
    print(f'mesh: {len(mesh.vertices)} verts, {len(mesh.faces)} faces -> {a.out}')


if __name__ == '__main__':
    main()
