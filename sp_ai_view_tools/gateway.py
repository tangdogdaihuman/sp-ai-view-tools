"""Image providers. Network code runs outside Painter's UI thread."""
import base64
import json
import time
import uuid
from pathlib import Path
from urllib import request, error, parse

SERVICES = {
    "APIMart": ("https://api.apimart.ai/v1", ["gpt-image-2", "gemini-3-pro-image-preview"]),
    "OpenAI": ("https://api.openai.com/v1", ["gpt-image-1.5", "gpt-image-2"]),
    "Gemini": ("https://generativelanguage.googleapis.com/v1beta", ["gemini-2.5-flash-image", "gemini-3-pro-image-preview"]),
    "GRSAI": ("https://grsaiapi.com", ["nano-banana-pro", "nano-banana-2.1", "gpt-image-2.6"]),
}
LIMIT = 48 * 1024 * 1024


def endpoint(url):
    url = url.strip().rstrip("/")
    parts = parse.urlsplit(url)
    if (parts.scheme != "https" or not parts.hostname or parts.username is not None
            or parts.fragment or parts.query or "\\" in url or any(c.isspace() for c in url)):
        raise ValueError("请填 HTTPS 接口根地址，不要包含密钥、参数或账号")
    return url


def mime(raw):
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    raise ValueError("需要有效的 PNG、JPEG 或 WebP 图片")


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def send(url, headers, data=None, binary=False):
    req = request.Request(url, data=data, headers=headers)
    try:
        with request.build_opener(NoRedirect()).open(req, timeout=150 if data else 35) as r:
            raw = r.read(LIMIT + 1)
    except error.HTTPError as exc:
        raise RuntimeError(f"接口 HTTP {exc.code}，请检查权限、模型、额度及输入参数") from None
    except (OSError, error.URLError):
        raise RuntimeError("网络异常，任务可能已提交。请在服务商后台核对后再重试") from None
    if len(raw) > LIMIT:
        raise ValueError("响应超过 48 MiB")
    return raw if binary else json.loads(raw)


def multipart(fields, images):
    boundary = uuid.uuid4().hex
    chunks = []
    for name, value in fields.items():
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    for idx, img in enumerate(images):
        kind = mime(img)
        chunks.append((f'--{boundary}\r\nContent-Disposition: form-data; name="image[]"; '
                       f'filename="source{idx}.{kind.split("/")[1]}"\r\nContent-Type: {kind}\r\n\r\n').encode())
        chunks.extend([img, b"\r\n"])
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), "multipart/form-data; boundary=" + boundary


class Client:
    def __init__(self, service, base, key, transport=send):
        self.service = service
        self.api_key = key
        self.base = endpoint(base)
        self.transport = transport

    def generate_from_prompt(self, **options):
        return self.generate_from_images([], **options)

    def generate_from_image(self, image_path, **options):
        return self.generate_from_images([image_path], **options)

    def generate_from_images(self, image_paths, prompt, model, aspect_ratio="auto",
                             image_size="1K", progress_cb=None, cancel_cb=None, **unused):
        def check():
            if cancel_cb and cancel_cb():
                raise RuntimeError("已停止本地等待，已提交的任务可能仍会计费")

        check()
        if not model.strip() or not self.api_key:
            raise ValueError("请先填写模型和 API Key")
        images = []
        for path in image_paths:
            with Path(path).open("rb") as f:
                raw = f.read(24 * 1024 * 1024 + 1)
            if len(raw) > 24 * 1024 * 1024 or sum(map(len, images)) + len(raw) > LIMIT:
                raise ValueError("单图上限 24 MiB，总计上限 48 MiB")
            mime(raw)
            images.append(raw)
        if len(images) > 14:
            raise ValueError("包含视口截图在内最多 14 张图片")
        headers = {"Authorization": "Bearer " + self.api_key}
        ratio = "1:1" if aspect_ratio in ("", None, "auto") else aspect_ratio
        params = dict(model=model, prompt=prompt, n=1)
        if self.service == "Gemini":
            headers = {"x-goog-api-key": self.api_key}
            route = "/models/" + parse.quote(model, safe="") + ":generateContent"
            parts = [{"inlineData": {"mimeType": mime(x), "data": base64.b64encode(x).decode()}} for x in images]
            parts.append({"text": prompt})
            cfg = {"aspectRatio": ratio}
            if "2.5-flash" not in model:
                cfg["imageSize"] = image_size.upper()
            params = {"contents": [{"parts": parts}], "generationConfig": {
                "responseModalities": ["TEXT", "IMAGE"], "imageConfig": cfg}}
        elif self.service == "OpenAI":
            route = "/images/edits" if images else "/images/generations"
            params["size"] = "1024x1024"
        elif self.service == "APIMart":
            route = "/images/generations"
            params.update(size=ratio, resolution=image_size.lower() if model.startswith("gpt-image") else image_size.upper())
            if images:
                params["image_urls"] = ["data:" + mime(x) + ";base64," + base64.b64encode(x).decode() for x in images]
        else:
            raise ValueError("不支持的协议")
        if self.service == "OpenAI" and images:
            body, headers["Content-Type"] = multipart(params, images)
        else:
            headers["Content-Type"] = "application/json"
            body = json.dumps(params).encode()
        check()
        reply = self.transport(self.base + route, headers, body)
        check()
        if self.service == "Gemini":
            parts = reply.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            blob = next(((p.get("inlineData") or p.get("inline_data"))["data"]
                         for p in parts if p.get("inlineData") or p.get("inline_data")), None)
            if not blob:
                raise ValueError("Gemini 未返回图片，请检查输入或模型限制")
            raw = base64.b64decode(blob, validate=True)
        else:
            entry = reply.get("data") or {}
            if isinstance(entry, list):
                entry = entry[0]
            if entry.get("task_id"):
                entry = self.poll(entry["task_id"], headers, check, progress_cb)
            if entry.get("b64_json"):
                raw = base64.b64decode(entry["b64_json"], validate=True)
            else:
                url = entry.get("url")
                if isinstance(url, list):
                    url = url[0] if url else None
                if not url or parse.urlsplit(url).scheme != "https":
                    raise ValueError("没有有效的 HTTPS 图片地址，请在服务商后台核对任务")
                check()
                raw = self.transport(url, {}, binary=True)
        check()
        mime(raw)
        return raw

    def poll(self, task, headers, check, progress):
        until = time.monotonic() + 900
        while time.monotonic() < until:
            check()
            row = self.transport(self.base + "/tasks/" + parse.quote(str(task), safe=""), headers)["data"]
            status = row["status"]
            if status == "completed":
                return row["result"]["images"][0]
            if status not in ("pending", "queued", "processing", "running", "submitted", "in_progress"):
                raise RuntimeError("云端任务失败或已取消，请核对控制台")
            if progress:
                progress(f"云端处理 {row.get('progress', 0)}%")
            for _ in range(15):
                check()
                time.sleep(.2)
        raise TimeoutError("等待超时，请到控制台查看任务，未自动重复提交")
