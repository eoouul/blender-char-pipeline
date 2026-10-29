"""Queue ControlNet + IP-Adapter generations on a local ComfyUI and collect the outputs.

Runs with ComfyUI's own Windows Python (stdlib only). Images are exchanged through ComfyUI's
input/output folders on disk.

  python comfy_client.py --control depth.png --style reference.webp --out out_dir \
      --width 1536 --height 1024 --prompt "..." [--seeds 1,2,3]
"""
import argparse, json, os, shutil, time, urllib.request

COMFY = os.environ.get('COMFY_DIR', r'C:\Users\aaewo\AI\ComfyUI')   # ComfyUI install (has input/ and output/)
URL = os.environ.get('COMFY_URL', 'http://127.0.0.1:8188')

NEG = ('lowres, worst quality, low quality, bad anatomy, bad hands, missing fingers, extra digits, cropped, '
       'jpeg artifacts, signature, watermark, username, text, blurry, multiple girls, 2girls, nsfw, '
       'realistic, 3d, photo')


def post(path, payload):
    req = urllib.request.Request(URL + path, data=json.dumps(payload).encode(), headers={'Content-Type': 'application/json'})
    return json.loads(urllib.request.urlopen(req).read())


def get(path):
    return json.loads(urllib.request.urlopen(URL + path).read())


def stage(src):
    name = 'cc_' + os.path.basename(src)
    shutil.copy(src, os.path.join(COMFY, 'input', name))
    return name


def workflow(a, seed, control_name, style_name, init_name=None):
    wf = {
        'ckpt': {'class_type': 'CheckpointLoaderSimple', 'inputs': {'ckpt_name': a.ckpt}},
        'pos': {'class_type': 'CLIPTextEncode', 'inputs': {'clip': ['ckpt', 1], 'text': a.prompt}},
        'neg': {'class_type': 'CLIPTextEncode', 'inputs': {'clip': ['ckpt', 1], 'text': a.negative or NEG}},
        'latent': ({'class_type': 'VAEEncode', 'inputs': {'pixels': ['iimg', 0], 'vae': ['ckpt', 2]}} if a.init else
                   {'class_type': 'EmptyLatentImage', 'inputs': {'width': a.width, 'height': a.height, 'batch_size': 1}}),
        'cimg': {'class_type': 'LoadImage', 'inputs': {'image': control_name}},
        'cn': {'class_type': 'ControlNetLoader', 'inputs': {'control_net_name': a.controlnet}},
        'cnt': {'class_type': 'SetUnionControlNetType', 'inputs': {'control_net': ['cn', 0], 'type': a.control_type}},
        'apply': {'class_type': 'ControlNetApplyAdvanced', 'inputs': {
            'positive': ['pos', 0], 'negative': ['neg', 0], 'control_net': ['cnt', 0], 'image': ['cimg', 0],
            'strength': a.cn_strength, 'start_percent': 0.0, 'end_percent': a.cn_end, 'vae': ['ckpt', 2]}},
    }
    cond = ['apply', 0], ['apply', 1]
    if not control_name:
        for k in ('cimg', 'cn', 'cnt', 'apply'):
            wf.pop(k)
        cond = ['pos', 0], ['neg', 0]
    if a.init:
        wf['iimg'] = {'class_type': 'LoadImage', 'inputs': {'image': init_name}}
    if a.edges:
        # second union pass: canny edges of the init render pin silhouettes and seams in place
        wf['canny'] = {'class_type': 'Canny', 'inputs': {'image': ['iimg', 0], 'low_threshold': 0.2, 'high_threshold': 0.5}}
        wf['cnt2'] = {'class_type': 'SetUnionControlNetType', 'inputs': {'control_net': ['cn', 0], 'type': 'canny/lineart/anime_lineart/mlsd'}}
        wf['apply2'] = {'class_type': 'ControlNetApplyAdvanced', 'inputs': {
            'positive': ['apply', 0], 'negative': ['apply', 1], 'control_net': ['cnt2', 0], 'image': ['canny', 0],
            'strength': a.edge_strength, 'start_percent': 0.0, 'end_percent': a.cn_end, 'vae': ['ckpt', 2]}}
        cond = ['apply2', 0], ['apply2', 1]
    model = ['ckpt', 0]
    if style_name:
        wf['simg'] = {'class_type': 'LoadImage', 'inputs': {'image': style_name}}
        wf['ipl'] = {'class_type': 'IPAdapterUnifiedLoader', 'inputs': {'model': model, 'preset': 'PLUS (high strength)'}}
        wf['ipa'] = {'class_type': 'IPAdapterAdvanced', 'inputs': {
            'model': ['ipl', 0], 'ipadapter': ['ipl', 1], 'image': ['simg', 0], 'weight': a.ip_weight,
            'weight_type': a.ip_type, 'combine_embeds': 'concat', 'start_at': 0.0, 'end_at': 1.0,
            'embeds_scaling': 'V only'}}
        model = ['ipa', 0]
    wf['ks'] = {'class_type': 'KSampler', 'inputs': {
        'model': model, 'positive': cond[0], 'negative': cond[1], 'latent_image': ['latent', 0],
        'seed': seed, 'steps': a.steps, 'cfg': a.cfg, 'sampler_name': 'euler_ancestral', 'scheduler': 'normal',
        'denoise': a.denoise if a.init else 1.0}}
    wf['dec'] = {'class_type': 'VAEDecode', 'inputs': {'samples': ['ks', 0], 'vae': ['ckpt', 2]}}
    wf['save'] = {'class_type': 'SaveImage', 'inputs': {'images': ['dec', 0], 'filename_prefix': a.prefix}}
    return wf


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--control', help='depth guide; omit for plain text-to-image')
    p.add_argument('--style')
    p.add_argument('--out', required=True)
    p.add_argument('--prompt', required=True)
    p.add_argument('--negative')
    p.add_argument('--width', type=int, default=1024)
    p.add_argument('--height', type=int, default=1024)
    p.add_argument('--seeds', default='1')
    p.add_argument('--steps', type=int, default=28)
    p.add_argument('--cfg', type=float, default=6.0)
    p.add_argument('--control-type', default='depth')
    p.add_argument('--cn-strength', type=float, default=0.55)
    p.add_argument('--cn-end', type=float, default=0.6)
    p.add_argument('--ip-weight', type=float, default=0.6)
    p.add_argument('--ip-type', default='style transfer')
    p.add_argument('--ckpt', default='Illustrious-XL-v1.0.safetensors')
    p.add_argument('--controlnet', default='xinsir-union-sdxl-promax.safetensors')
    p.add_argument('--prefix', default='cc')
    p.add_argument('--init', help='img2img source (e.g. a toon render of the model)')
    p.add_argument('--denoise', type=float, default=0.6)
    p.add_argument('--edges', action='store_true', help='add a canny ControlNet pass from --init')
    p.add_argument('--edge-strength', type=float, default=0.5)
    p.add_argument('--name', help='output file name (single seed)')
    a = p.parse_args()
    os.makedirs(a.out, exist_ok=True)
    cname = stage(a.control) if a.control else None
    sname = stage(a.style) if a.style else None
    iname = stage(a.init) if a.init else None
    for seed in [int(s) for s in a.seeds.split(',')]:
        t0 = time.time()
        pid = post('/prompt', {'prompt': workflow(a, seed, cname, sname, iname)})['prompt_id']
        while True:
            h = get('/history/' + pid)
            if pid in h:
                break
            time.sleep(1)
        st = h[pid].get('status', {})
        if st.get('status_str') == 'error':
            print('ERROR', json.dumps(st.get('messages', [])[-1:], ensure_ascii=False)[:2000])
            continue
        for node in h[pid]['outputs'].values():
            for im in node.get('images', []):
                src = os.path.join(COMFY, 'output', im.get('subfolder', ''), im['filename'])
                dst = os.path.join(a.out, a.name or f'{a.prefix}_seed{seed}.png')
                shutil.copy(src, dst)
                print(f'OK seed={seed} {time.time() - t0:.1f}s -> {dst}')


if __name__ == '__main__':
    main()
