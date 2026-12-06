"""玩法交付模块。

设计、代码、场景、素材在各自的 Agent 里产生。
本包只做两件事：把互不依赖的任务分成并行波次，以及把已经生成的文件正式挂进可运行场景。
"""

from src.pipeline.assemble import assemble_playable

__all__ = ["assemble_playable"]
