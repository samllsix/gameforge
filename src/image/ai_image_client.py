"""GameForge - AI Image Client

支持多个 AI 图像生成 API：
- Step Image Edit 2 (stepfun.com)
- SenseNova U1.5 Lite (sensenova.cn)
- 阿里云百炼 Qwen-Image（dashscope，同步文生图）

降级链：
AI API → 程序化生成（ProceduralSpriteGenerator）
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import sys
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _find_repo_root() -> str:
    cwd = os.getcwd()
    if os.path.isdir(os.path.join(cwd, "src", "image")):
        return cwd
    here = os.path.dirname(os.path.abspath(__file__))
    cur = here
    for _ in range(6):
        if os.path.isdir(os.path.join(cur, "src", "image")):
            return cur
        cur = os.path.dirname(cur)
    return cwd


_repo_root = _find_repo_root()
if _repo_root not in sys.path:
    sys.path.insert(0, _repo_root)


@dataclass
class ImageResult:
    """图像生成结果"""
    success: bool
    image_path: Optional[str] = None
    image_base64: Optional[str] = None
    prompt: str = ""
    size: Tuple[int, int] = (512, 512)
    seed: Optional[int] = None
    provider: str = ""
    error: Optional[str] = None
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        result: Dict[str, Any] = {
            "success": self.success,
            "prompt": self.prompt,
            "size": list(self.size),
            "provider": self.provider,
        }
        if self.image_path:
            result["image_path"] = self.image_path
        if self.image_base64:
            result["image_base64"] = self.image_base64[:200] + "..."
        if self.seed is not None:
            result["seed"] = self.seed
        if self.error:
            result["error"] = self.error
        if self.metadata:
            result["metadata"] = self.metadata
        return result


class BaseImageProvider(ABC):
    """图像生成提供者基类"""

    def __init__(self, api_key: str, base_url: str):
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")

    @abstractmethod
    async def generate_image(
        self,
        prompt: str,
        size: Tuple[int, int] = (512, 512),
        seed: Optional[int] = None,
        **kwargs: Any,
    ) -> ImageResult:
        """生成图像"""
        ...

    def _save_image(
        self, image_bytes: bytes, prompt: str, output_dir: str
    ) -> str:
        """保存图像到文件"""
        from PIL import Image
        import io

        os.makedirs(output_dir, exist_ok=True)

        seed = abs(hash(prompt)) % (2**32)
        timestamp = int(time.time())
        filename = f"ai_{seed}_{timestamp}.png"
        filepath = os.path.join(output_dir, filename)

        image = Image.open(io.BytesIO(image_bytes))
        image.save(filepath)

        return filepath


class StepImageProvider(BaseImageProvider):
    """Step Image Edit 2 API 提供者"""

    # Step API 支持的有效尺寸
    SUPPORTED_SIZES = [
        (1024, 1024),
        (768, 1360),
        (896, 1184),
        (1360, 768),
        (1184, 896),
    ]

    def __init__(self, api_key: str, base_url: str = "https://api.stepfun.com/step_plan/v1"):
        super().__init__(api_key, base_url)

    def _find_closest_size(self, size: Tuple[int, int]) -> Tuple[int, int]:
        """找到最接近的有效尺寸"""
        w, h = size
        # 检查是否已经是有效尺寸
        if (w, h) in self.SUPPORTED_SIZES:
            return (w, h)
        
        # 找到最接近的有效尺寸
        min_diff = float('inf')
        best_size = self.SUPPORTED_SIZES[0]
        
        for sw, sh in self.SUPPORTED_SIZES:
            diff = abs(sw - w) + abs(sh - h)
            if diff < min_diff:
                min_diff = diff
                best_size = (sw, sh)
        
        return best_size

    async def generate_image(
        self,
        prompt: str,
        size: Tuple[int, int] = (512, 512),
        seed: Optional[int] = None,
        output_dir: str = r"D:\comfyui\output",
        **kwargs: Any,
    ) -> ImageResult:
        """使用 Step Image Edit 2 API 生成图像"""
        try:
            import httpx

            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }

            # 使用正确的端点
            endpoint = "/images/generations"
            
            # 调整尺寸到有效值
            actual_size = self._find_closest_size(size)
            size_str = f"{actual_size[0]}x{actual_size[1]}"

            payload = {
                "model": "step-image-edit-2",
                "prompt": prompt,
                "size": size_str,
                "n": 1,
            }

            # i2i（P3）：参考图 data URI。step-image-edit-2 在 /images/generations
            # 上接受 image_urls，实测为真编辑语义（参考图黑边框可被完整保留）。
            image_urls = kwargs.get("image_urls")
            if image_urls:
                payload["image_urls"] = list(image_urls)

            if seed is not None:
                payload["seed"] = seed

            async with httpx.AsyncClient(timeout=60.0) as client:
                response = await client.post(
                    f"{self.base_url}{endpoint}",
                    headers=headers,
                    json=payload,
                )
                response.raise_for_status()
                data = response.json()

            image_data = data["data"][0]
            image_b64 = image_data.get("b64_json") or image_data.get("url", "")

            if image_b64 and image_b64.startswith("http"):
                async with httpx.AsyncClient(timeout=60.0) as client:
                    img_resp = await client.get(image_b64)
                    img_resp.raise_for_status()
                    image_bytes = img_resp.content
            else:
                image_bytes = base64.b64decode(image_b64)

            image_path = self._save_image(image_bytes, prompt, output_dir)

            return ImageResult(
                success=True,
                image_path=image_path,
                image_base64=image_b64,
                prompt=prompt,
                size=actual_size,
                seed=seed,
                provider="step-image-edit-2",
                metadata={
                    "model": "step-image-edit-2",
                    "requested_size": size,
                    "actual_size": actual_size,
                    "api_response": data,
                },
            )

        except Exception as e:
            return ImageResult(
                success=False,
                prompt=prompt,
                size=size,
                provider="step-image-edit-2",
                error=str(e),
            )


class SenseNovaImageProvider(BaseImageProvider):
    """SenseNova U1.5 Lite API 提供者"""

    # 尝试不同的模型名称
    MODEL_NAMES = [
        "U1.5-Lite",
        "U1.5-Lite-image",
        "senseimage-2",
        "image",
        "text-to-image",
    ]

    def __init__(self, api_key: str, base_url: str = "https://token.sensenova.cn/v1"):
        super().__init__(api_key, base_url)

    async def generate_image(
        self,
        prompt: str,
        size: Tuple[int, int] = (512, 512),
        seed: Optional[int] = None,
        output_dir: str = r"D:\comfyui\output",
        **kwargs: Any,
    ) -> ImageResult:
        """使用 SenseNova API 生成图像"""
        try:
            import httpx

            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }

            # 尝试不同的端点和模型
            endpoints = [
                "/images/generations",
                "/v1/images/generations",
            ]
            
            payload_base = {
                "prompt": prompt,
                "size": f"{size[0]}x{size[1]}",
                "n": 1,
            }
            
            if seed is not None:
                payload_base["seed"] = seed

            async with httpx.AsyncClient(timeout=60.0) as client:
                last_error = None
                data = None
                
                for endpoint in endpoints:
                    for model in self.MODEL_NAMES:
                        payload = {**payload_base, "model": model}
                        
                        try:
                            response = await client.post(
                                f"{self.base_url}{endpoint}",
                                headers=headers,
                                json=payload,
                            )
                            if response.status_code == 200:
                                data = response.json()
                                break
                            elif response.status_code not in (404, 400):
                                response.raise_for_status()
                            last_error = f"{endpoint}/{model}: {response.status_code}"
                        except httpx.HTTPStatusError as e:
                            last_error = f"{endpoint}/{model}: {e.response.status_code}"
                            if e.response.status_code not in (404, 400):
                                raise
                    
                    if data:
                        break
                
                if not data:
                    raise Exception(f"All endpoints/models failed. Last error: {last_error}")

            image_data = data["data"][0]
            image_b64 = image_data.get("b64_json") or image_data.get("url", "")

            if image_b64 and image_b64.startswith("http"):
                async with httpx.AsyncClient(timeout=60.0) as client:
                    img_resp = await client.get(image_b64)
                    img_resp.raise_for_status()
                    image_bytes = img_resp.content
            else:
                image_bytes = base64.b64decode(image_b64)

            image_path = self._save_image(image_bytes, prompt, output_dir)

            return ImageResult(
                success=True,
                image_path=image_path,
                image_base64=image_b64,
                prompt=prompt,
                size=size,
                seed=seed,
                provider="sensenova",
                metadata={
                    "model": model,
                    "api_response": data,
                },
            )

        except Exception as e:
            return ImageResult(
                success=False,
                prompt=prompt,
                size=size,
                provider="sensenova",
                error=str(e),
            )


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return default
    return str(raw).strip().lower() in {"1", "true", "yes", "on"}


class DashScopeImageProvider(BaseImageProvider):
    """阿里云百炼 Qwen-Image 同步文生图。

    接口：POST {base}/services/aigc/multimodal-generation/generation
    默认模型 qwen-image-2.0（自由分辨率）。qwen-image / plus / max
    只接受一组固定尺寸，会就近吸附。
    图生图：把 image_urls（data URI 或公网 URL）放进 content，官方支持 1–3 张。
    """

    # qwen-image / qwen-image-plus / qwen-image-max 的可选分辨率
    FIXED_SIZES = [
        (1664, 928),
        (1472, 1104),
        (1328, 1328),
        (1104, 1472),
        (928, 1664),
    ]
    MIN_AREA = 512 * 512
    MAX_AREA = 2048 * 2048

    def __init__(
        self,
        api_key: str,
        base_url: str = "https://dashscope.aliyuncs.com/api/v1",
        model: str = "qwen-image-2.0",
        prompt_extend: bool = False,
    ):
        super().__init__(api_key, base_url)
        self.model = model or "qwen-image-2.0"
        self.prompt_extend = prompt_extend

    def _uses_fixed_sizes(self) -> bool:
        name = self.model.lower()
        if any(tag in name for tag in ("2.0", "3.0")):
            return False
        return name.startswith("qwen-image")

    def resolve_size(self, size: Tuple[int, int]) -> Tuple[int, int]:
        """把请求尺寸收进模型允许的范围。"""
        w, h = max(1, int(size[0])), max(1, int(size[1]))
        if self._uses_fixed_sizes():
            # 先贴宽高比，再贴面积，避免正方形请求被吸到 4:3
            return min(
                self.FIXED_SIZES,
                key=lambda item: (
                    abs((item[0] / item[1]) - (w / h)),
                    abs(item[0] * item[1] - w * h),
                ),
            )

        area = w * h
        if area < self.MIN_AREA:
            scale = (self.MIN_AREA / area) ** 0.5
            w, h = max(1, round(w * scale)), max(1, round(h * scale))
        elif area > self.MAX_AREA:
            scale = (self.MAX_AREA / area) ** 0.5
            w, h = max(1, round(w * scale)), max(1, round(h * scale))

        if w / h > 8:
            w = h * 8
        elif h / w > 8:
            h = w * 8
        return w, h

    async def generate_image(
        self,
        prompt: str,
        size: Tuple[int, int] = (1024, 1024),
        seed: Optional[int] = None,
        output_dir: str = r"D:\comfyui\output",
        **kwargs: Any,
    ) -> ImageResult:
        """调用百炼同步接口生成图像，并把结果下载到本地。"""
        try:
            import httpx

            actual_size = self.resolve_size(size)
            content: List[Dict[str, str]] = []
            for url in kwargs.get("image_urls") or []:
                if url:
                    content.append({"image": url})
            content.append({"text": prompt})

            parameters: Dict[str, Any] = {
                "size": f"{actual_size[0]}*{actual_size[1]}",
                "n": 1,
                "prompt_extend": self.prompt_extend,
                "watermark": False,
            }
            if seed is not None:
                parameters["seed"] = int(seed)

            payload = {
                "model": self.model,
                "input": {
                    "messages": [
                        {"role": "user", "content": content},
                    ]
                },
                "parameters": parameters,
            }
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            }
            endpoint = f"{self.base_url}/services/aigc/multimodal-generation/generation"

            async with httpx.AsyncClient(timeout=180.0, follow_redirects=True) as client:
                response = await client.post(endpoint, headers=headers, json=payload)
                if response.status_code >= 400:
                    return ImageResult(
                        success=False,
                        prompt=prompt,
                        size=size,
                        provider="dashscope",
                        error=f"HTTP {response.status_code}: {response.text[:800]}",
                    )
                data = response.json()
                if data.get("code"):
                    return ImageResult(
                        success=False,
                        prompt=prompt,
                        size=size,
                        provider="dashscope",
                        error=f"{data.get('code')}: {data.get('message')}",
                        metadata={"request_id": data.get("request_id")},
                    )

                image_ref = self._extract_image_ref(data)
                if not image_ref:
                    return ImageResult(
                        success=False,
                        prompt=prompt,
                        size=size,
                        provider="dashscope",
                        error="响应里没有图像",
                        metadata={"request_id": data.get("request_id")},
                    )
                image_bytes = await self._load_image_bytes(client, image_ref)

            image_path = self._save_image(image_bytes, prompt, output_dir)
            usage = data.get("usage") or {}
            return ImageResult(
                success=True,
                image_path=image_path,
                prompt=prompt,
                size=(
                    int(usage.get("width") or actual_size[0]),
                    int(usage.get("height") or actual_size[1]),
                ),
                seed=seed,
                provider="dashscope",
                metadata={
                    "model": self.model,
                    "requested_size": list(size),
                    "actual_size": list(actual_size),
                    "request_id": data.get("request_id"),
                },
            )
        except Exception as e:
            return ImageResult(
                success=False,
                prompt=prompt,
                size=size,
                provider="dashscope",
                error=str(e),
            )

    @staticmethod
    def _extract_image_ref(data: Dict[str, Any]) -> str:
        choices = (data.get("output") or {}).get("choices") or []
        if not choices:
            return ""
        content = ((choices[0].get("message") or {}).get("content")) or []
        for item in content:
            if isinstance(item, dict) and item.get("image"):
                return str(item["image"])
        return ""

    @staticmethod
    async def _load_image_bytes(client: Any, image_ref: str) -> bytes:
        if image_ref.startswith("data:"):
            b64 = image_ref.split(",", 1)[1]
            return base64.b64decode(b64)
        if image_ref.startswith("http://") or image_ref.startswith("https://"):
            img_resp = await client.get(image_ref)
            img_resp.raise_for_status()
            return img_resp.content
        return base64.b64decode(image_ref)


class AIImageClient:
    """AI 图像生成客户端

    提供统一的接口，支持多个 AI 图像生成 API。
    当 API 调用失败时，自动降级到程序化生成。
    """

    def __init__(
        self,
        output_dir: str = r"D:\comfyui\output",
        step_api_key: Optional[str] = None,
        step_base_url: str = "https://api.stepfun.com/step_plan/v1",
        sensenova_api_key: Optional[str] = None,
        sensenova_base_url: str = "https://token.sensenova.cn/v1",
        dashscope_api_key: Optional[str] = None,
        dashscope_base_url: str = "https://dashscope.aliyuncs.com/api/v1",
        dashscope_model: Optional[str] = None,
        prefer_provider: Optional[str] = None,
        fallback_to_procedural: bool = True,
    ):
        self.output_dir = output_dir
        os.makedirs(output_dir, exist_ok=True)

        # 未显式传 key 时从环境变量读取（与 create_default_client / ImageMCPServer 行为一致），
        # 否则直接构造会静默得到一个无 provider 的客户端、全部走程序化兜底
        if step_api_key is None:
            step_api_key = os.getenv("STEP_API_KEY", "")
        if step_base_url == "https://api.stepfun.com/step_plan/v1":
            step_base_url = os.getenv("STEP_BASE_URL", step_base_url)
        if sensenova_api_key is None:
            sensenova_api_key = os.getenv("SENSENOVA_API_KEY", "")
        if sensenova_base_url == "https://token.sensenova.cn/v1":
            sensenova_base_url = os.getenv("SENSENOVA_BASE_URL", sensenova_base_url)
        if dashscope_api_key is None:
            dashscope_api_key = os.getenv("DASHSCOPE_API_KEY", "")
        if dashscope_base_url == "https://dashscope.aliyuncs.com/api/v1":
            dashscope_base_url = os.getenv("DASHSCOPE_BASE_URL", dashscope_base_url)
        if not dashscope_model:
            dashscope_model = os.getenv("DASHSCOPE_IMAGE_MODEL", "qwen-image-2.0")
        if prefer_provider is None:
            prefer_provider = os.getenv("IMAGE_PREFER_PROVIDER", "none") or "none"

        try:
            from src.utils.llm_client import llm_stub_enabled

            if llm_stub_enabled():
                step_api_key = ""
                sensenova_api_key = ""
                dashscope_api_key = ""
        except Exception:  # noqa: BLE001
            pass
        if str(prefer_provider).strip().lower() in {
            "", "none", "off", "0", "false", "no", "deepseek",
        }:
            step_api_key = ""
            sensenova_api_key = ""
            dashscope_api_key = ""

        self.providers: Dict[str, BaseImageProvider] = {}

        if step_api_key:
            self.providers["step"] = StepImageProvider(
                api_key=step_api_key,
                base_url=step_base_url,
            )

        if sensenova_api_key:
            self.providers["sensenova"] = SenseNovaImageProvider(
                api_key=sensenova_api_key,
                base_url=sensenova_base_url,
            )

        if dashscope_api_key:
            self.providers["dashscope"] = DashScopeImageProvider(
                api_key=dashscope_api_key,
                base_url=dashscope_base_url,
                model=dashscope_model,
                prompt_extend=_env_bool("DASHSCOPE_PROMPT_EXTEND", False),
            )

        self.prefer_provider = prefer_provider
        self.fallback_to_procedural = fallback_to_procedural

        # 程序化生成器作为兜底
        if fallback_to_procedural:
            try:
                from src.image.procedural.procedural_sprite_generator import (
                    ProceduralSpriteGenerator,
                )
                self._procedural = ProceduralSpriteGenerator(output_dir=output_dir)
            except Exception:
                self._procedural = None
        else:
            self._procedural = None

    def _run_async(self, coro):
        """安全地运行异步代码"""
        try:
            loop = asyncio.get_running_loop()
            # 如果已经在事件循环中，使用 nest_asyncio 或创建任务
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                future = pool.submit(asyncio.run, coro)
                return future.result()
        except RuntimeError:
            # 没有运行的事件循环
            return asyncio.run(coro)

    def _reference_data_uris(self, paths: Optional[List[str]]) -> List[str]:
        """把本地参考图路径转成 data URI 列表（P3 i2i）。

        不存在/读取失败/非图片的文件跳过——参考图是增强项，
        缺一张不应让整次生成失败（退化为文生图）。
        """
        if not paths:
            return []
        uris: List[str] = []
        for p in paths:
            try:
                with open(p, "rb") as f:
                    raw = f.read()
                if not raw:
                    continue
                ext = os.path.splitext(p)[1].lower()
                mime = {
                    ".png": "image/png",
                    ".jpg": "image/jpeg",
                    ".jpeg": "image/jpeg",
                    ".webp": "image/webp",
                }.get(ext, "image/png")
                uris.append(f"data:{mime};base64,{base64.b64encode(raw).decode()}")
            except OSError:
                continue
        return uris

    def generate_image(
        self,
        prompt: str,
        size: Optional[List[int]] = None,
        seed: Optional[int] = None,
        provider: Optional[str] = None,
        genre: Optional[str] = None,
        palette_base: Optional[str] = None,
        camera: Optional[str] = None,
        slot: Optional[str] = None,
        reference_image_paths: Optional[List[str]] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """生成图像（同步接口）

        Args:
            prompt: 图像描述
            size: [width, height]
            seed: 随机种子
            provider: 指定提供者（step、sensenova 或 dashscope），None 表示自动选择
            genre: 游戏品类（推断相机视角，见 style.apply_art_style）
            palette_base: 主题包调色板基色（决定调色倾向）
            camera: 相机模式（2d_side_view / top_down / ...）
            reference_image_paths: 参考图本地路径（i2i 图生图，P3）。
                Step 的 step-image-edit-2 走 /images/generations + image_urls
                （实测编辑语义有效：黑边框参考图可被完整保留）；
                百炼 Qwen-Image 把 image_urls 放进 messages.content；
                SenseNova 等不支持的 provider 会静默忽略，退化为文生图。

        Returns:
            生成结果字典
        """
        from src.image.style import apply_art_style
        # 全局美术风格约束：所有 AI 生图统一为《重生细胞》伪像素风
        prompt = apply_art_style(
            prompt,
            genre=genre,
            palette_base=palette_base,
            camera=camera,
            slot=slot,
        )

        # i2i：本地参考图 → data URI，经 kwargs 透传给 provider（P3）
        ref_uris = self._reference_data_uris(reference_image_paths)
        if ref_uris:
            kwargs["image_urls"] = ref_uris

        if size is None:
            size = [512, 512]
        w, h = size[0], size[1]

        # 选择提供者
        provider_name = provider or self.prefer_provider
        provider_instance = self.providers.get(provider_name)

        if provider_instance is None and self.providers:
            provider_name = list(self.providers.keys())[0]
            provider_instance = self.providers[provider_name]

        # 尝试 AI API
        last_ai_error = None
        if provider_instance:
            try:
                coro = provider_instance.generate_image(
                    prompt=prompt,
                    size=(w, h),
                    seed=seed,
                    output_dir=self.output_dir,
                    **kwargs,
                )
                result = self._run_async(coro)
                if result.success:
                    return result.to_dict()
                last_ai_error = result.error or f"{provider_name} returned success=False"
            except Exception as e:
                last_ai_error = str(e)
                print(f"[ai-image] generation failed: {e}", file=sys.stderr)

        # 降级到程序化生成
        if self.fallback_to_procedural and self._procedural is not None:
            procedural_result = self._procedural.generate_image(
                prompt=prompt, size=size, seed=seed
            )
            procedural_result["provider"] = "procedural-fallback"
            return procedural_result

        return {
            "success": False,
            "error": last_ai_error or "No image provider available",
            "prompt": prompt,
            "size": size,
            "provider": provider_name if provider_instance else None,
        }

    def get_available_providers(self) -> List[str]:
        """获取可用的图像生成提供者"""
        return list(self.providers.keys())


def create_default_client() -> AIImageClient:
    """创建默认的 AI 图像客户端

    从环境变量读取配置：
    - STEP_API_KEY: Step API 密钥
    - STEP_BASE_URL: Step API 基础 URL
    - SENSENOVA_API_KEY: SenseNova API 密钥
    - SENSENOVA_BASE_URL: SenseNova API 基础 URL
    - DASHSCOPE_API_KEY: 阿里云百炼 API 密钥
    - DASHSCOPE_BASE_URL: 百炼 API 基础 URL
    - DASHSCOPE_IMAGE_MODEL: 百炼生图模型，默认 qwen-image-2.0
    - IMAGE_PREFER_PROVIDER: 优先提供者（step / sensenova / dashscope）
    """
    output_dir = os.getenv("IMAGE_OUTPUT_DIR", r"D:\comfyui\output")
    return AIImageClient(output_dir=output_dir)
