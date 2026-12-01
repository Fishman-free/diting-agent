"""谛听手机端与画像同步（局域网 + PWA）。

本机 HERMES_HOME 是唯一真源；手机是「操作日志 + 快照」客户端：离线先入队，
联网后批量重放（op_id 幂等），按内容 etag 拉取快照。

模块职责：
- store     sync.db：设备（token 只存 sha256）、一次性配对码、配对失败限速、操作日志、修订号
- apply     kind → handler 表驱动分发（memory.* / profile.set / interest.signal /
            interaction / share.screen / ip.follow），幂等重放，成功递增修订号
- snapshot  快照 {revision, etag, user, memory, profile, interests, consent, longtask, follows}，
            etag 由内容算出（桌面直接改 USER.md 也会变）
- follows   明星/IP 关注模块（diting.recommend.ip_link）的延迟适配，缺失时降级为 unsupported
- runtime   mobile.json 运行记录、局域网地址、分离启动/停止、状态汇总（CLI 与桌面后端共用）
- server    独立 FastAPI 应用：PWA 静态资源 + /api/pair|snapshot|ops|share|unpair
- make_icons  从品牌图生成 PWA 图标（可重跑）
- __main__  python -m diting.sync serve|pair|devices|revoke|status|start|stop

红线 D-08：同步写入的画像只喂推荐与呈现，永不进入甄别判定分数。
"""

from .apply import HANDLERS, Applier, Op, OpError
from .snapshot import build_snapshot, content_etag
from .store import Device, PairCode, PairError, PairRateLimited, SyncStore, data_dir

__all__ = [
           "HANDLERS",
           "Applier",
           "Device",
           "Op",
           "OpError",
           "PairCode",
           "PairError",
           "PairRateLimited",
           "SyncStore",
           "build_snapshot",
           "content_etag",
           "data_dir",
]
