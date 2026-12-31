#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
================================================================================
 local_customize.py —— 本地一键自定义脚本（webhtv / tangtv 项目）
================================================================================
在【本地克隆下来的项目根目录】运行：

    python local_customize.py        （或 python local_customize.py）
    python custom/local_customize.py --force  # 强制模式：跳过幂等判断，全部重写

脚本会直接修改你本地项目文件，自动完成以下全部自定义：

  [1] applicationId 安装包名 + 自动补全 buildFeatures { viewBinding true }
      （注意：namespace 保持上游 com.fongmi.android.tv，绝不修改）
  [2] app 显示名称（英文 / 简体 / 繁体 多语言 strings.xml + AndroidManifest 硬编码 label）
  [3] app 启动图标（程序化生成整套，cat 风格为卡通蓝猫头）：
      - 旧版 launcher：mipmap-mdpi/hdpi/xhdpi/xxhdpi/xxxhdpi（ic_launcher.png + round.webp）
      - 自适应图标（API26+）：mipmap-anydpi-v26（背景矢量 + 彩色前景 PNG + monochrome 矢量）
      - TV banner 320x180（leanback drawable + adaptive xml）
      - Play Store 512x512、App 内 Logo 600px、通知栏图标（纯白扁平）、网页 favicon.ico
      - 耳朵根部沿头圆圆弧贴合；内白耳为收尖楔子，底边与外耳根同心
  [4] 开机启动图 startup_logo.png、手机端启动图 mobile_startup.png
  [5] AndroidManifest 接线：
      - android:label 若为硬编码则改成 @string
      - android:banner 强制指向 @drawable/ic_banner（320x180 长方形），
        banner PNG 同时写入 drawable-xhdpi 与 drawable-nodpi，适配当贝桌面等 TV 启动器
  [6] 设置页作者链接（URL_GITHUB / URL_CNB）
  [7] 「检查更新」链接替换（Github.java / GithubProxy.java / 对应单测）：
      上游 Silent1566 改为你配置的 GitHub 仓库 + CNB 仓库
  [8] 更新机制改为 CNB 优先：
      先拉 https://cnb.cool/<slug>/-/git/raw/main/apk/xx.json 版本清单，
      APK 走 CNB Release 直链下载；CNB 不可用时自动回退 GitHub
  [9] CNB 发布脚本 sync-cnb-release.sh 中的 CNB_REPO_SLUG / URL
 [10] Android Release 工作流 yml（CNB 地址 + 执行权限 + Gradle 缓存清理 + sync_cnb 默认勾选 + OCI 开关）
 [10b] settings.gradle 仓库韧性：Google Maven 前置，Maven 429/断连后继续回退 JitPack/Aliyun
 [11] 内存参数固化到 gradle.properties（org.gradle.jvmargs / workers.max / r8.maxWorkers，
      解决 R8 OOM: Java heap space；并清理 workflow 中残留的 GRADLE_OPTS，杜绝双源冲突）
 [12] 最终校验：namespace / applicationId / 签名 / Gradle 仓库与 CI 缓存配置

【重要警告】
  1. namespace 必须保持上游原值 com.fongmi.android.tv，本脚本绝不修改它。
     项目 Java 源码全部硬编码 import com.fongmi.android.tv.R / databinding.*，
     改 namespace 会导致上百个 cannot find symbol 编译错误。
  2. 修改完成后，用 git 提交并推送到你的构建仓库（如 tangtv），
     再触发 Android Release 工作流即可打包生成 APK。
  3. 当贝桌面 v4.x 会强缓存旧图标：装新 APK 后需在当贝「设置-清除桌面缓存」
     （或卸载旧版 -> 清缓存 -> 重装 -> 重启），否则仍显示旧方形图标。

【配置】
  配置集中在下方 CONFIG 字典；若项目里存在 custom/config.env，
  会优先读取 config.env 覆盖 CONFIG（适合多人/多机不改脚本本体）。

【使用前准备】
  把自定义素材放进项目 custom/ 目录（没有就新建）：
    - startup_logo.png  开机启动图（可选）
    - mobile_startup.png 手机端启动图（可选）
================================================================================
"""

import glob
import os
import re
import time
try:
    from PIL import Image, ImageDraw, ImageFilter, ImageEnhance  # 图标生成/缩放需要
except ImportError:
    pass
try:
    import yaml as _yaml  # 可选：用于校验 workflow YAML 改完后仍可解析
    _YAML_OK = True
except Exception:
    _yaml = None
    _YAML_OK = False
import shutil
import sys
import subprocess
# numpy 用于图标「填满适配」的轮廓采样与图标一致性像素比对。
# 注意：这里只尝试导入，不再在「模块导入阶段」自动 pip install ——
#   · 导入即联网安装会拖慢 CI，且离线/受限网络环境会直接崩在 import 上；
#   · 只跑纯文本改写（--force 之外的名/包名/链接等）时其实根本用不到 numpy。
# 真正需要时由 _ensure_numpy() 按需兜底安装。
try:
    import numpy as np
except ImportError:
    np = None


def _ensure_icon_dependencies():
    """按需安装并绑定图标链路依赖 Pillow + numpy。"""
    global Image, ImageDraw, ImageFilter, ImageEnhance, np
    missing = []
    try:
        import PIL  # noqa: F401
    except Exception:
        missing.append("Pillow")
    if np is None:
        missing.append("numpy")
    if missing:
        print(f"[INFO] 图标生成/校验需要 {' + '.join(missing)}，正在自动安装 ...")
        try:
            subprocess.check_call(
                [sys.executable, "-m", "pip", "install", "--upgrade", "Pillow", "numpy"],
                stdout=subprocess.DEVNULL,
            )
        except Exception:
            print("[ERROR] 图标依赖自动安装失败，请手动运行后重试:")
            print('        python -m pip install --upgrade Pillow numpy')
            return False
    try:
        from PIL import Image, ImageDraw, ImageFilter, ImageEnhance
        import numpy as np
        globals()["Image"] = Image
        globals()["ImageDraw"] = ImageDraw
        globals()["ImageFilter"] = ImageFilter
        globals()["ImageEnhance"] = ImageEnhance
        globals()["np"] = np
        return True
    except Exception as e:
        print(f"[ERROR] 图标依赖安装后仍无法导入: {e}")
        print('        请手动执行: python -m pip install --upgrade Pillow numpy')
        return False


def _ensure_numpy():
    """保留旧函数名兼容外部调用；实际同时确保 Pillow 可用。"""
    return _ensure_icon_dependencies()


import xml.etree.ElementTree as ET

# Windows 控制台即时刷新输出，避免日志"卡住不动"的假象（每行 print 立即显示）
try:
    sys.stdout.reconfigure(line_buffering=True, encoding="utf-8", errors="replace")
except Exception:
    pass

# ==============================================================================
# 失败登记表：把「无需修改（SKIP）」和「真的处理失败」区分开
# ------------------------------------------------------------------------------
# 原实现里各步骤的返回值含义偏窄：False 既可能是「本来就是目标状态、无需改动」，
# 也可能是「处理失败」。于是 main() 里除了图标那一步，其它步骤的失败
#（Java 写回校验不过、YAML 被破坏、XML 解析失败…）都只是打印一行 [ERROR]
# 就继续往下走，最终仍以 0 退出 —— 一份坏文件照样会被提交、被 CI 拿去打包。
# 这里用一张全局登记表把真失败收上来，main() 结尾据此以非零码退出。
FAILURES = []


def _fail(msg):
    """登记一条真实失败（main() 结尾汇总并以非零码退出）。返回 False 便于 return _fail(...)。"""
    FAILURES.append(str(msg))
    return False


# ==============================================================================
# ★★★ 配置区：按你的需要修改下面的值 ★★★
# （如果项目里存在 custom/config.env，脚本会优先读取 config.env 覆盖这里的值）
# ==============================================================================
CONFIG = {
    # APK 安装包名（只改安装标识，不影响源码编译；namespace 保持上游原样）
    "PACKAGE_NAME": "com.silent.android.tangtv",
    # 默认 / 英文 app 名称
    "APP_NAME": "TANG TV",
    # 简体中文 app 名称（与繁体一致，使用「湯影視」）
    "APP_NAME_ZH_CN": "湯影視",
    # 繁体中文 app 名称
    "APP_NAME_ZH_TW": "湯影視",
    # versionName 后缀，例如 "-beta1"，不需要就留空 ""
    "VERSION_NAME_SUFFIX": "",
    # CNB 仓库地址（真实存在的仓库，格式：用户名/仓库名）
    "CNB_REPO_SLUG": "tangtang.com.cn.kul/juntv",
    # custom/ 目录下的开机启动图文件名
    "STARTUP_LOGO": "startup_logo.png",
    # custom/ 目录下的手机端启动图文件名
    "MOBILE_STARTUP": "mobile_startup.png",
    # 程序化生成图标的风格：cat（默认，卡通蓝猫头）、3d（高级立体浮雕）或 iphone17（带光影）
    "ICON_STYLE": "cat",
    # 猫咪眼睛虹膜配色：
    #   amber 琥珀金（默认，暖色与青色头撞色、最醒目，呼应金铃铛）
    #   emerald 翡翠绿（与青色头部邻近色、柔和协调）
    #   sapphire 宝石蓝（冷色统一、通透）
    #   aqua 碧眼湖青（与头部同色系、整体感强）
    #   violet 紫罗兰（呼应紫粉背景、活泼）
    #   none 原版黑白眼（无彩色虹膜）
    "EYE_IRIS": "amber",
    # 设置页「作者链接」：URL_GITHUB / URL_CNB（留空则不修改对应链接）
    "AUTHOR_GITHUB": "https://github.com/alantang1977/tj",
    "AUTHOR_CNB": "https://cnb.cool/tangtang.com.cn.kul/juntv",
    # 「检查更新」链接：GitHub 仓库（格式：用户名/仓库名）；CNB 部分自动用 CNB_REPO_SLUG
    "UPDATE_GITHUB_REPO": "alantang1977/tj",
}

# ---------------------------------------------------------------------------
# 下面代码一般不需要修改
# ---------------------------------------------------------------------------

# 脚本所在目录：兼容「放在项目根目录」和「放在 custom/ 目录」两种情况
# 用 app/build.gradle 是否存在来判断项目根目录，比仅靠目录名更稳妥
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if os.path.exists(os.path.join(_SCRIPT_DIR, "app", "build.gradle")):
    REPO_ROOT = _SCRIPT_DIR
elif os.path.exists(os.path.join(os.path.dirname(_SCRIPT_DIR), "app", "build.gradle")):
    REPO_ROOT = os.path.dirname(_SCRIPT_DIR)
else:
    # 回退：按目录名判断（兼容项目根目录本身叫 custom 的罕见情况）
    if os.path.basename(_SCRIPT_DIR) == "custom":
        REPO_ROOT = os.path.dirname(_SCRIPT_DIR)
    else:
        REPO_ROOT = _SCRIPT_DIR

CUSTOM_DIR = os.path.join(REPO_ROOT, "custom")

# 强制模式：跳过所有幂等判断，强制重写所有可修改文件
# 用法：python local_customize.py --force
# 适用场景：上游同步后文件形态变化、怀疑脚本假阳性 SKIP、或需要确保所有修改落地
FORCE_MODE = False
# --auto-rollback：写盘后若读盘校验失败，自动把文件还原成修改前内容，
# 绝不把"自己都验证不过"的文件留在工作区（宁可保持上游原样，也不让 CI 报错）
AUTO_ROLLBACK = False

# ==============================================================================
# 图标生成模块（整合自 custom/gen_app_icon.py）
# 用 Pillow 程序化生成整套应用图标：launcher / adaptive / banner / 通知栏 / favicon
# 风格由 CONFIG["ICON_STYLE"] 控制：3d（默认）或 iphone17
# ==============================================================================
GRAD_A = (0x8B, 0x5C, 0xF6)      # 左上 紫罗兰
GRAD_C = (0x5C, 0xBF, 0xF6)      # 新增：亮青 (流光过渡)
GRAD_MID = (0xF0, 0x9E, 0xE0)    # 中间 亮洋红
GRAD_B = (0xF4, 0x72, 0xB6)      # 右下 粉红
GRAD_A_HEX = "#8B5CF6"
GRAD_B_HEX = "#F472B6"
WHITE = (255, 255, 255, 255)
HOLE = (0, 0, 0, 0)
SS = 5          # 超采样倍率，先大图绘制再降采样得到干净边缘（5x 比 4x 边缘更锐利）
# [LEGACY] 下面 5 个缩放系数是「旧版：先按固定倍数放大再裁切」时代的产物。
# 现在猫的填满适配统一由 place_cat_fill() 二分求解，这几个常量已不再被任何代码引用，
# 只是保留数值供调参对照；确认无参考价值后可整块删除。
CAT_ZOOM = 1.24  # 圆形用：配合下移使耳尖到圆弧=15px、绿项圈底到底边=15px（512尺寸）
CAT_ZOOM_ROUNDED = 1.43  # 圆角(0.22)用：配合下移使耳尖到圆角弧=15px、绿项圈底到底边=15px
CAT_ZOOM_SQUIRCLE = 1.357  # 自适应圆角(0.30)用：配合下移使耳尖到圆角弧≈15px、绿项圈底到底边≈15px
CAT_ZOOM_SQUARE = 1.55  # 方形用：bbox居中后上下左右各留15px（直边无裁切，无需下移）
CAT_ZOOM_BANNER = 1.68   # TV Banner 用：上下留约2px，猫高度几乎填满
CAT_KEEP_ALPHA = 80  # 视为“实体猫”的 alpha 下限（腮红115/暗边130保留，弱光晕26/60剔除）
# 手机版 launcher 在“最大化填满+耳/领均衡”之后的额外整体上移量（占短边比例）。
# place_cat_fill 内部会钳制：上移后耳侧仍保留安全余量，耳尖绝不触边、不超出画布。
LAUNCHER_LIFT_ROUNDED = 14 / 512   # 圆角 launcher：@512 上移 14px（项圈底缝35、猫顶20底30）
LAUNCHER_LIFT_CIRCLE = 40 / 512    # 圆形 launcher：@512 上移 40px（项圈底缝73、猫顶68底69）
# 自适应图标前景（API26+ 真机实际显示的 ic_launcher_foreground）的放大与上移参数。
# 关键：现代 Android 优先用自适应图标而非 legacy 位图，前景猫必须放大填满并居中，
# 否则真机要么偏下、要么偏小。
#   头部放大 ADAPTIVE_HEAD_K=1.12（与手机 legacy launcher 一致，脸/头饱满）；
#   安全圆半径比 ADAPTIVE_SAFE_RATIO=0.41（猫占比约60.9%：耳尖留安全缝、
#     绿项圈在任何裁切形状下都完整不被切；1/3 偏小、0.42/62.5% 过满会触边/切项圈）；
#   整体上移 ADAPTIVE_FOREGROUND_LIFT=20/432（视觉重心居中）。
# TV Banner 前景为横版，保持原版：head_k=1.0、safe_ratio=1/3、lift=0。
ADAPTIVE_HEAD_K = 1.12
ADAPTIVE_SAFE_RATIO = 0.41
ADAPTIVE_FOREGROUND_LIFT = 20 / 432
VIEWPORT = 512  # VectorDrawable 视口边长
# 渐变内缩比例（沿用原逻辑）
GRAD_INSET_ADAPTIVE = 1.0 / 6.0
GRAD_INSET_CIRCLE = 0.1464
GRAD_INSET_ROUNDED = 0.0644
GRAD_INSET_SQUARE = 0.0
REPO = REPO_ROOT  # 指向项目根目录（由 local_customize.py 定义）
# --- 字标几何参数（重新调整以平衡视觉大小）---
R_STEM = 0.26          # 笔画宽度 / h
R_T_W = 0.85           # T 横条宽度 / h (从 1.0 缩小至 0.85，不再突出占位)
R_J_W = 0.6            # J 占位宽度 / h (微调了 J 的定位间距)
R_GAP = 0.1            # T 与 J 的间距 / h
R_TOTAL = R_T_W + R_GAP + R_J_W
# 字标占画面宽度的比例（沿用原值）
FILL_SAFE = 0.52
FILL_LEGACY = 0.70
FILL_CIRCLE = 0.64
FILL_NOTIFY = 0.88
# 小尺寸降级阈值
WORDMARK_MIN_PX = 32
# [LEGACY/未引用] 小尺寸降级现在只用 WORDMARK_MIN_PX 判定，FILL_BADGE 已无引用点
FILL_BADGE = 0.68
# 3D 立体参数（已提高厚度强化立体感）
THICK_RATIO = 0.18      # 微小厚度 / h
OFFSET_RATIO = 0.35     # 偏移比例
def layout(size, fill):
    """按画面尺寸和填充比算出字标的基准几何。"""
    total_w = size * fill
    h = total_w / R_TOTAL
    x0 = (size - total_w) / 2
    y0 = (size - h) / 2
    return x0, y0, h
def draw_wordmark(size, fill, style="3d"):
    """绘制高级立体浮雕 T 和 J 字标（RGBA 图层）。

    支持风格：
    - 3d: 高级立体浮雕（含阴影、厚度、内侧高光、微渐变）
    - iphone17: 带OLED发光（兼具立体感）
    """
    layer = Image.new("RGBA", (size, size), HOLE)
    d = ImageDraw.Draw(layer)
    x0, y0, h = layout(size, fill)
    s = h * R_STEM
    thick = h * THICK_RATIO
    off = thick * OFFSET_RATIO
    # ----- T 的几何 -----
    t_bar_w = h * R_T_W
    t_bar_h = s
    t_stem_x = x0 + (t_bar_w - s) / 2
    t_stem_y = y0 + s
    t_stem_h = h - s
    # ----- J 的几何（缩短主体，顶部圆点与T平齐，底部严格对齐）-----
    j_x = x0 + h * (R_T_W + R_GAP)
    j_stem_w = h * 0.32          # 加宽 J 的竖干，使其与 T 的粗细匹配

    # 顶部圆点不能超过 T 顶边，圆心与 T 顶边平齐
    j_dot_r = j_stem_w * 0.57
    j_dot_cx = j_x + j_stem_w / 2
    j_dot_cy = y0 + j_dot_r      # 圆心位于 y0 线上，圆点顶边刚好平齐 T 顶边

    # J竖干缩短，底部对齐 y0+h，顶部让出圆点和间隙
    gap = s * 0.15
    j_stem_y = j_dot_cy + j_dot_r + gap  # 竖干顶部位置
    j_stem_h = (y0 + h) - j_stem_y       # 缩短后的竖干高度

    # 钩子（向左延伸，底部对齐）
    hook_w = j_stem_w * 0.9
    hook_h = j_stem_w * 0.55
    hook_x = j_x - hook_w
    hook_y = y0 + h - hook_h
    # === 精确视觉重心绝对居中修正（在原有物理居中基础上叠加） ===
    real_left = min(x0, hook_x)
    real_right = max(x0 + t_bar_w, j_x + j_stem_w)
    real_w = real_right - real_left
    # 计算 T 和 J 的视觉中心
    t_center = x0 + (t_bar_w / 2)
    j_center = (hook_x + (j_x + j_stem_w)) / 2
    visual_center = (t_center + j_center) / 2
    # 计算物理中心与视觉中心的偏移量
    physical_center = real_left + real_w / 2
    visual_offset = visual_center - physical_center
    # 在原计算基础上减去偏移量，达到视觉绝对居中
    shift_x = (size - real_w) / 2 - real_left - visual_offset
    x0 += shift_x
    t_stem_x += shift_x
    j_x += shift_x
    hook_x += shift_x
    j_dot_cx += shift_x
    # 定义所有区块（修改 J 竖干的区块坐标）
    blocks = [
        (x0, y0, t_bar_w, t_bar_h),
        (t_stem_x, t_stem_y, s, t_stem_h),
        (j_x, j_stem_y, j_stem_w, j_stem_h),
        (hook_x, hook_y, hook_w, hook_h),
    ]
    if fill == FILL_NOTIFY:
        # 系统强制要求：通知栏小图标必须为纯白透明，无任何阴影和渐变
        for x, y, w, bh in blocks:
            d.rectangle([x, y, x + w, y + bh], fill=WHITE)
        d.ellipse([j_dot_cx - j_dot_r, j_dot_cy - j_dot_r,
                   j_dot_cx + j_dot_r, j_dot_cy + j_dot_r], fill=WHITE)
        return layer
    # === 绘制高级立体浮雕挤出层（带环境阴影） ===
    # 1. 先在底层绘制极深的柔和阴影（模拟悬浮）
    shadow_layer = Image.new("RGBA", (size, size), HOLE)
    sd = ImageDraw.Draw(shadow_layer)
    for x, y, w, bh in blocks:
        sd.rectangle([x + off, y + thick, x + w + off, y + bh + thick], fill=(60, 20, 80, 150))
    # 圆圈的深阴影
    sd.ellipse([j_dot_cx - j_dot_r + off, j_dot_cy - j_dot_r + thick,
                j_dot_cx + j_dot_r + off, j_dot_cy + j_dot_r + thick], fill=(60, 20, 80, 150))

    shadow_layer = shadow_layer.filter(ImageFilter.GaussianBlur(radius=thick * 0.8))
    layer.alpha_composite(shadow_layer)
    # 2. 绘制主体的颜色挤出层（右面、底面偏暗色）
    for x, y, w, bh in blocks:
        d.rectangle([x + off, y + thick, x + w + off, y + bh + thick], fill=(120, 50, 140, 255)) # 深紫
    # 圆圈挤出层
    d.ellipse([j_dot_cx - j_dot_r + off, j_dot_cy - j_dot_r + thick,
                j_dot_cx + j_dot_r + off, j_dot_cy + j_dot_r + thick], fill=(120, 50, 140, 255))
    # === 绘制核心主体（含微渐变，模拟抛光表面）===
    # 绘制 T 和 J 表面（纯白渐变色，边缘带微蓝灰）
    for x, y, w, bh in blocks:
        d.rectangle([x, y, x + w, y + bh], fill=WHITE)

    # 绘制圆圈表面
    d.ellipse([j_dot_cx - j_dot_r, j_dot_cy - j_dot_r,
               j_dot_cx + j_dot_r, j_dot_cy + j_dot_r], fill=WHITE)
    # === 绘制高级液态玻璃立体三角形 ===
    tri_h = j_dot_r * 0.95
    tri_w = tri_h * 0.9

    # 完美居中修正：将质心（视觉重心）调整到圆心位置
    left_x = j_dot_cx - tri_w / 3
    right_x = j_dot_cx + 2 * tri_w / 3
    top_y = j_dot_cy - tri_h / 2
    bottom_y = j_dot_cy + tri_h / 2
    # 1. 极小投影（3D浮起感）
    proj_offset = int(s * 0.04)
    proj_layer = Image.new("RGBA", (size, size), HOLE)
    pd = ImageDraw.Draw(proj_layer)
    pd.polygon([(left_x + proj_offset, top_y + proj_offset),
                (left_x + proj_offset, bottom_y + proj_offset),
                (right_x + proj_offset, j_dot_cy + proj_offset)], fill=(0, 0, 0, 80))
    proj_layer = proj_layer.filter(ImageFilter.GaussianBlur(radius=thick * 0.2))
    layer.alpha_composite(proj_layer)
    # 2. 制作圆角蒙版（利用轻微高斯模糊实现液滴圆角）
    tri_mask = Image.new("L", (size, size), 0)
    td = ImageDraw.Draw(tri_mask)
    td.polygon([(left_x, top_y), (left_x, bottom_y), (right_x, j_dot_cy)], fill=255)
    tri_mask = tri_mask.filter(ImageFilter.GaussianBlur(radius=1.8))  # 超采样4倍，实际圆角很理想
    # 3. 内发光（边缘光晕 - 呼应流光背景）
    glow_layer = Image.new("RGBA", (size, size), HOLE)
    gd = ImageDraw.Draw(glow_layer)
    expand = int(s * 0.06)
    gd.polygon([(left_x - expand, top_y - expand),
                (left_x - expand, bottom_y + expand),
                (right_x + expand, j_dot_cy)], fill=(*GRAD_B, 100))
    glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=thick * 0.3))
    layer.alpha_composite(glow_layer)
    # 4. 绘制受光渐变（模拟液滴/玻璃宝石质感，左上受光泛白，右下深紫）
    grad_layer = Image.new("RGBA", (size, size), HOLE)
    gd = ImageDraw.Draw(grad_layer)
    for i in range(size * 2):
        t = i / (size * 2)
        # 左上 -> 右下渐变
        if t < 0.5:
            t2 = t * 2
            r = int(255 + (GRAD_A[0] - 255) * t2)
            g = int(255 + (GRAD_A[1] - 255) * t2)
            b = int(255 + (GRAD_A[2] - 255) * t2)
        else:
            t2 = (t - 0.5) * 2
            r = int(GRAD_A[0] + (GRAD_MID[0] - GRAD_A[0]) * t2)
            g = int(GRAD_A[1] + (GRAD_MID[1] - GRAD_A[1]) * t2)
            b = int(GRAD_A[2] + (GRAD_MID[2] - GRAD_A[2]) * t2)
        gd.line([(i, 0), (0, i)], fill=(r, g, b, 255))
    # 利用蒙版将渐变抠入
    layer.paste(grad_layer, (0, 0), tri_mask)
    # 5. 边缘高光（锐利水晶切割感）
    hd = ImageDraw.Draw(layer)
    hd.line([(left_x + 2, top_y + 2), (left_x + 2, bottom_y - 2)], fill=(255, 255, 255, 200), width=int(s * 0.04))
    hd.line([(left_x + 2, top_y + 2), (right_x - 2, j_dot_cy)], fill=(255, 255, 255, 200), width=int(s * 0.04))
    # === 添加内侧高光与阴影（提升立体浮雕质感）===
    highlight = Image.new("RGBA", (size, size), HOLE)
    hd = ImageDraw.Draw(highlight)

    # T和J的立体高光（顶部和左侧亮线）
    for x, y, w, bh in blocks:
        hd.line([(x + 1, y + 1), (x + w - 1, y + 1)], fill=(255, 255, 255, 210), width=int(s * 0.08))
        hd.line([(x + 1, y + 1), (x + 1, y + bh - 1)], fill=(255, 255, 255, 210), width=int(s * 0.08))

    # 圆圈高光（顶部和左侧弧线）
    hd.arc([j_dot_cx - j_dot_r, j_dot_cy - j_dot_r, j_dot_cx + j_dot_r, j_dot_cy + j_dot_r], start=180, end=270, fill=(255, 255, 255, 210), width=int(s * 0.08))

    layer.alpha_composite(highlight)
    # 如果是 iPhone17 风格，增加发光效果（OLED光晕）
    if style == "iphone17":
        glow_layer = Image.new("RGBA", (size, size), HOLE)
        gd = ImageDraw.Draw(glow_layer)
        # 在字母下方增加光斑
        gd.ellipse([j_dot_cx - j_dot_r*1.5, j_dot_cy - j_dot_r*1.5,
                    j_dot_cx + j_dot_r*1.5, j_dot_cy + j_dot_r*1.5], fill=(*GRAD_B, 60))
        glow_layer = glow_layer.filter(ImageFilter.GaussianBlur(radius=s * 0.3))
        layer.alpha_composite(glow_layer)
    return layer
def draw_badge(size):
    """只画 J 的立体浮雕轮廓（用于小尺寸降级），尺寸保持与主图一致。"""
    layer = Image.new("RGBA", (size, size), HOLE)
    d = ImageDraw.Draw(layer)
    s = size * 0.32
    h = size * 0.8
    x = (size - s) / 2
    y = (size - h) / 2

    # 计算圆点：顶部与整体顶边对齐
    j_dot_r = s * 0.57
    j_dot_cx = x + s / 2
    j_dot_cy = y + j_dot_r

    # 钩子（向左延伸，底部对齐）
    hook_w = s * 0.9
    hook_h = s * 0.55
    hook_x = x - hook_w
    hook_y = y + h - hook_h

    # === 视觉重心绝对居中修正 ===
    real_left = min(x, hook_x)
    real_right = x + s
    real_w = real_right - real_left
    # J的视觉中心（只有J，直接取J的中心）
    j_center = (hook_x + x + s) / 2
    visual_center = j_center
    physical_center = real_left + real_w / 2
    visual_offset = visual_center - physical_center
    shift_x = (size - real_w) / 2 - real_left - visual_offset
    x += shift_x
    hook_x += shift_x
    j_dot_cx += shift_x
    # 微厚度挤出
    d.rectangle([x + 2, y + 2, x + s + 2, y + h + 2], fill=(120, 50, 140, 120))
    d.ellipse([j_dot_cx - j_dot_r + 2, j_dot_cy - j_dot_r + 2,
               j_dot_cx + j_dot_r + 2, j_dot_cy + j_dot_r + 2], fill=(120, 50, 140, 120))
    d.rectangle([x, y, x + s, y + h], fill=WHITE)
    d.ellipse([j_dot_cx - j_dot_r, j_dot_cy - j_dot_r,
               j_dot_cx + j_dot_r, j_dot_cy + j_dot_r], fill=WHITE)

    # 钩子
    d.rectangle([hook_x, hook_y, hook_x + hook_w, hook_y + hook_h], fill=WHITE)
    return layer
# --- 位图绘制（流光溢彩渐变）---
def _smoothstep(t):
    """平滑插值函数，让渐变更加柔和灵动。"""
    return t * t * (3 - 2 * t)
def make_gradient(size, inset=0.0):
    """四重色彩平滑对角线性渐变，带有流光质感。"""
    grad = Image.new("RGB", (size, size))
    px = grad.load()
    denom = 2.0 * (size - 1)
    span = max(1e-6, 1.0 - 2.0 * inset)

    for y in range(size):
        for x in range(size):
            t = (x + y) / denom
            t = min(1.0, max(0.0, (t - inset) / span))
            t = _smoothstep(t)

            # 四段色彩插值 (紫 -> 青 -> 洋红 -> 粉)
            if t < 0.33:
                t2 = t / 0.33
                r = round(GRAD_A[0] + (GRAD_C[0] - GRAD_A[0]) * t2)
                g = round(GRAD_A[1] + (GRAD_C[1] - GRAD_A[1]) * t2)
                b = round(GRAD_A[2] + (GRAD_C[2] - GRAD_A[2]) * t2)
            elif t < 0.66:
                t2 = (t - 0.33) / 0.33
                r = round(GRAD_C[0] + (GRAD_MID[0] - GRAD_C[0]) * t2)
                g = round(GRAD_C[1] + (GRAD_MID[1] - GRAD_C[1]) * t2)
                b = round(GRAD_C[2] + (GRAD_MID[2] - GRAD_C[2]) * t2)
            else:
                t2 = (t - 0.66) / 0.34
                r = round(GRAD_MID[0] + (GRAD_B[0] - GRAD_MID[0]) * t2)
                g = round(GRAD_MID[1] + (GRAD_B[1] - GRAD_MID[1]) * t2)
                b = round(GRAD_MID[2] + (GRAD_B[2] - GRAD_MID[2]) * t2)

            px[x, y] = (r, g, b)

    return grad.convert("RGBA")
def add_iphone17_background_flare(img):
    """在背景中心增加柔和的径向光斑。"""
    overlay = Image.new("RGBA", img.size, HOLE)
    d = ImageDraw.Draw(overlay)
    w, h = img.size
    center_x, center_y = w * 0.4, h * 0.4
    radius = w * 0.4
    d.ellipse([center_x - radius, center_y - radius,
               center_x + radius, center_y + radius], fill=(255, 255, 255, 35))
    overlay = overlay.filter(ImageFilter.GaussianBlur(radius=w * 0.1))
    return Image.alpha_composite(img, overlay)
def _mask(size, shape, radius_ratio=0.0):
    m = Image.new("L", (size, size), 0)
    md = ImageDraw.Draw(m)
    if shape == "circle":
        md.ellipse([0, 0, size - 1, size - 1], fill=255)
    elif shape == "rounded":
        md.rounded_rectangle([0, 0, size - 1, size - 1],
                             radius=size * radius_ratio, fill=255)
    else:
        md.rectangle([0, 0, size - 1, size - 1], fill=255)
    return m

# ===== 卡通蓝猫头风格（V7：圆角耳 + 球体头 + 项圈铃铛 + 光晕）=====
import math as _math
CAT_BLUE_TOP = (235, 245, 215, 255)
CAT_BLUE_MID = (170, 205, 130, 255)
CAT_BLUE_BOT = (100, 150, 80, 255)
CAT_BLUE_SIDE = (60, 100, 50, 255)
CAT_PINK = (255, 150, 180, 255)
CAT_DARK = (15, 60, 60, 255)
CAT_NOSE = (247, 122, 152, 255)
CAT_COLLAR = (7, 193, 96, 255)
CAT_COLLAR_HL = (120, 230, 190, 255)
CAT_BELL = (252, 188, 48, 255)
# 铃铛配色（默认金色，与原外观完全一致；可整体换色时一并替换以下常量）
CAT_FACE = (247, 240, 228, 255)        # 脸盘底色（暖白）
CAT_BELL_DARK = (180, 120, 0, 100)     # 铃铛底部暗弧
CAT_BELL_HI1 = (255, 225, 150, 235)    # 主高光
CAT_BELL_HI2 = (255, 245, 200, 160)    # 次高光
CAT_BELL_ARC = (255, 240, 190, 190)    # 顶部受光弧
CAT_BELL_WAVE = (255, 185, 70, 255)    # 声波（alpha 由代码按层递减）
CAT_BELL_SLOT = (15, 60, 60, 255)      # 中缝与锤

# 彩色虹膜配色：outer=虹膜外缘主色, inner=靠瞳孔亮色, ring=最外圈深色描边
EYE_SCHEMES = {
    "amber":    {"outer": (240, 165, 45),  "inner": (255, 226, 150), "ring": (176, 104, 16)},
    "emerald":  {"outer": (74, 196, 132),  "inner": (190, 245, 205), "ring": (24, 128, 80)},
    "sapphire": {"outer": (86, 158, 240),  "inner": (190, 222, 255), "ring": (24, 84, 178)},
    "aqua":     {"outer": (60, 206, 196),  "inner": (185, 245, 240), "ring": (16, 128, 128)},
    "violet":   {"outer": (160, 122, 232), "inner": (222, 205, 255), "ring": (96, 60, 178)},
}
_IRIS_TILE_CACHE = {}


def _iris_tile(diameter, scheme):
    """生成径向渐变虹膜 RGBA 方块（带缓存）。中心亮 -> 外缘主色 -> 最外圈深色环。"""
    key = (int(diameter), scheme["outer"], scheme["inner"], scheme["ring"])
    if key in _IRIS_TILE_CACHE:
        return _IRIS_TILE_CACHE[key]
    s = max(2, int(diameter))
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    px = img.load()
    c = (s - 1) / 2.0
    outer, inner, ring = scheme["outer"], scheme["inner"], scheme["ring"]
    for y in range(s):
        for x in range(s):
            dist = _math.hypot(x - c, y - c) / (s / 2.0)
            if dist > 1.0:
                continue
            if dist > 0.90:
                col = ring
            elif dist > 0.55:
                t = (dist - 0.55) / 0.35
                col = tuple(int(inner[i] + (outer[i] - inner[i]) * t) for i in range(3))
            else:
                t = (dist / 0.55) ** 0.8
                col = tuple(int(inner[i] + (outer[i] - inner[i]) * t) for i in range(3))
            px[x, y] = (col[0], col[1], col[2], 255)
    _IRIS_TILE_CACHE[key] = img
    return img


def _rounded_poly(draw, pts, radius, fill, steps=12):
    """绘制圆角多边形（顶点用二次贝塞尔圆滑）。"""
    n = len(pts)
    out = []
    for i in range(n):
        V = pts[i]; A = pts[(i - 1) % n]; B = pts[(i + 1) % n]
        vlen = _math.hypot(V[0] - A[0], V[1] - A[1])
        alen = _math.hypot(V[0] - B[0], V[1] - B[1])
        ra = min(radius, vlen * 0.5); rb = min(radius, alen * 0.5)
        P1 = (V[0] + (A[0] - V[0]) * ra / vlen, V[1] + (A[1] - V[1]) * ra / vlen)
        P2 = (V[0] + (B[0] - V[0]) * rb / alen, V[1] + (B[1] - V[1]) * rb / alen)
        for s in range(steps + 1):
            t = s / steps
            x = (1 - t) * (1 - t) * P1[0] + 2 * (1 - t) * t * V[0] + t * t * P2[0]
            y = (1 - t) * (1 - t) * P1[1] + 2 * (1 - t) * t * V[1] + t * t * P2[1]
            out.append((x, y))
    draw.polygon(out, fill=fill)


def _ray_circle_hit(P, Q, cc, R):
    """射线 P→Q 与圆（圆心 cc、半径 R）在 P→Q 方向上的交点。

    用于放大版白楔形内耳：白尖 P 保持原版位置，沿原版白楔侧边方向
    求与放大头圆的交点，得到贴在放大头圆上的新基底（白楔自然缩短）。
    无交点返回 None。
    """
    dx, dy = Q[0] - P[0], Q[1] - P[1]
    ox, oy = P[0] - cc[0], P[1] - cc[1]
    d2 = dx * dx + dy * dy
    if d2 < 1e-12:
        return None
    b = 2.0 * (ox * dx + oy * dy)
    c = ox * ox + oy * oy - R * R
    disc = b * b - 4.0 * d2 * c
    if disc < 0:
        return None
    sq = _math.sqrt(disc)
    t1 = (-b - sq) / (2.0 * d2)
    t2 = (-b + sq) / (2.0 * d2)
    ts = [t for t in (t1, t2) if t >= -1e-9]
    if not ts:
        return None
    t = min(ts)
    return (P[0] + t * dx, P[1] + t * dy)


def draw_cat(size, head_k=1.12):
    """绘制居中的卡通蓝猫头（广告级布光版，RGBA 透明底图层）。

    head_k: 头部球体放大系数（默认 1.12，下巴锚定向上长；耳朵与项圈保持原尺寸原位）。
            传 1.0 即为原版不放大猫头（TV Banner / 其他非手机版图标用）。

    三点布光：主光左上、补光右侧、轮廓光右缘。
    元素：圆角三角耳（渐变白耳）、径向渐变球头、腮红、闭眼+睫毛、
    粉鼻水滴高光、ω嘴、胡须、项圈织物高光、金属铃铛、偏移双层光晕、接触投影。
    """
    layer = Image.new("RGBA", (size, size), HOLE)
    d = ImageDraw.Draw(layer)
    cx = size * 0.5
    r = size * 0.25
    head_cy = size * 0.5 + r * 0.08
    hx, hy = cx - r, head_cy - r
    ER = r * 0.10

    # ===== 头后光晕（偏移左上，紫蓝混色，双层）=====
    halo_cx, halo_cy = cx - r * 0.12, head_cy - r * 0.12
    halo_out = Image.new("RGBA", (size, size), HOLE)
    ImageDraw.Draw(halo_out).ellipse([halo_cx - r * 1.25, halo_cy - r * 1.25,
                                       halo_cx + r * 1.25, halo_cy + r * 1.25],
                                      fill=(190, 225, 255, 26))
    halo_out = halo_out.filter(ImageFilter.GaussianBlur(radius=r * 0.35))
    layer.alpha_composite(halo_out)
    halo_in = Image.new("RGBA", (size, size), HOLE)
    ImageDraw.Draw(halo_in).ellipse([halo_cx - r * 1.10, halo_cy - r * 1.10,
                                      halo_cx + r * 1.10, halo_cy + r * 1.10],
                                     fill=(205, 232, 255, 60))
    halo_in = halo_in.filter(ImageFilter.GaussianBlur(radius=r * 0.18))
    layer.alpha_composite(halo_in)

    # ===== 耳朵（圆角三角，耳根沿头圆圆弧贴合）=====
    # 把耳根两端投影到头圆（半径 r）上，耳底边不再是直线弦，
    # 而是沿头圆走的短弧；耳尖位置 / 里外分色 / 颜色保持不变。
    def _round_tip(pts, tip_idx, radius):
        """只把多边形第 tip_idx 个顶点用二次贝塞尔圆角（其余边保持原样）。"""
        V = pts[tip_idx]; A = pts[tip_idx - 1]; B = pts[tip_idx + 1]
        vlen = _math.hypot(V[0] - A[0], V[1] - A[1])
        alen = _math.hypot(V[0] - B[0], V[1] - B[1])
        ra = min(radius, vlen * 0.5); rb = min(radius, alen * 0.5)
        P1 = (V[0] + (A[0] - V[0]) * ra / vlen, V[1] + (A[1] - V[1]) * ra / vlen)
        P2 = (V[0] + (B[0] - V[0]) * rb / alen, V[1] + (B[1] - V[1]) * rb / alen)
        out = list(pts[:tip_idx])
        for s in range(13):
            t = s / 12
            x = (1 - t) * (1 - t) * P1[0] + 2 * (1 - t) * t * V[0] + t * t * P2[0]
            y = (1 - t) * (1 - t) * P1[1] + 2 * (1 - t) * t * V[1] + t * t * P2[1]
            out.append((x, y))
        out.extend(pts[tip_idx + 1:])
        return out

    def ear_geom(side):
        if side < 0:
            tip = (cx - r * 1.24, head_cy - r * 1.15)
            outer_raw = (cx - r * 0.96, head_cy - r * 0.45)
            inner_raw = (cx - r * 0.46, head_cy - r * 0.78)
        else:
            tip = (cx + r * 1.24, head_cy - r * 1.15)
            outer_raw = (cx + r * 0.96, head_cy - r * 0.45)
            inner_raw = (cx + r * 0.46, head_cy - r * 0.78)
        # 耳根两点投影到头圆上（方位角不变，半径统一为 r）
        def proj(pt):
            dx = pt[0] - cx; dy = pt[1] - head_cy
            dist = _math.hypot(dx, dy)
            return (cx + dx * r / dist, head_cy + dy * r / dist)
        outer = proj(outer_raw); inner = proj(inner_raw)
        a_outer = _math.atan2(outer[1] - head_cy, outer[0] - cx)
        a_inner = _math.atan2(inner[1] - head_cy, inner[0] - cx)
        da = a_inner - a_outer
        while da > _math.pi: da -= 2 * _math.pi
        while da < -_math.pi: da += 2 * _math.pi
        n_arc = 24
        arc_pts = [(cx + r * _math.cos(a_outer + da * (i / n_arc)),
                    head_cy + r * _math.sin(a_outer + da * (i / n_arc))) for i in range(n_arc + 1)]
        mid_idx = n_arc // 2
        return tip, inner, outer, arc_pts, mid_idx, a_outer, a_inner, da

    for side in (-1, 1):
        tip, inner, outer, arc_pts, mid_idx, a_outer, a_inner, da = ear_geom(side)
        # 外侧半（晴空藏蓝）：tip -> outer -> 沿弧 -> mid -> tip
        outer_half = _round_tip([tip] + arc_pts[:mid_idx + 1], 0, ER)
        d.polygon(outer_half, fill=CAT_BLUE_SIDE)
        # 内侧半（蜜桃珊瑚点缀）：tip -> mid -> 沿弧 -> inner -> tip
        inner_half = _round_tip([tip] + arc_pts[mid_idx:], 0, ER)
        d.polygon(inner_half, fill=(250, 150, 120, 255))
        # 耳根即头圆圆弧，不再画直线弦 / 深色缝线

    # ===== 头部/脸部整体放大（下巴锚定；耳朵与项圈保持原尺寸、原位）=====
    # 耳朵已按 (r, head_cy) 画完。头部球体与脸部五官改用放大后的 (r, head_cy)：
    # 半径 ×head_k、圆心上移 r*(head_k-1)，使头圆最底点（下巴）位置不变、向上长；
    # 白楔形内耳与项圈/铃铛绘制前会把 (r, head_cy) 还原，故二者不受影响。
    _r0, _cy0 = r, head_cy
    r = _r0 * head_k
    head_cy = _cy0 - _r0 * (head_k - 1.0)
    hx, hy = cx - r, head_cy - r

    # ===== 球体头：径向渐变（主光左上）=====
    head_mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(head_mask).ellipse([hx, hy, hx + 2 * r, hy + 2 * r], fill=255)
    # 光源中心在左上
    lx, ly = cx - r * 0.35, head_cy - r * 0.45
    hgrad = Image.new("RGBA", (size, size), HOLE)
    hgd = ImageDraw.Draw(hgrad)
    # 用像素距离计算径向渐变
    import math
    for yy in range(int(hy), int(hy + 2 * r)):
        for xx in range(int(hx), int(hx + 2 * r)):
            dist = math.sqrt((xx - lx) ** 2 + (yy - ly) ** 2)
            max_d = r * 1.5
            k = min(1.0, dist / max_d)
            if k < 0.5:
                t = k * 2
                c = tuple(int(CAT_BLUE_TOP[i] + (CAT_BLUE_MID[i] - CAT_BLUE_TOP[i]) * t) for i in range(3))
            else:
                t = (k - 0.5) * 2
                # 暗部带一点冷青（冰川环境色反射）
                c_mid = CAT_BLUE_MID
                c_bot = (CAT_BLUE_BOT[0] + 5, CAT_BLUE_BOT[1] + 10, CAT_BLUE_BOT[2] + 5)
                c = tuple(int(c_mid[i] + (c_bot[i] - c_mid[i]) * t) for i in range(3))
            hgd.point((xx, yy), fill=c + (255,))
    layer.paste(hgrad, (0, 0), head_mask)

    # ===== 白楔形内耳 =====
    # 放大版（head_k>1）：白尖保持原版位置，基底沿白楔侧边方向求交贴到放大头圆，
    # 白楔随头部放大自然缩短、与外耳耳根贴合不分离（耳朵设计元素一致，仅缩小调整）；
    # 原版（head_k=1）：基底贴原版头圆。
    rh_big, hh_big = r, head_cy          # 放大头圆参数（球体头刚画完）
    r, head_cy = _r0, _cy0               # 切回原版参数计算耳朵几何 / 白尖

    # 纯白亮光耳内（内嵌小楔子：白尖朝耳尖，底边沿头圆弧、与外耳根对齐）
    for side in (-1, 1):
        tip, inner, outer, arc_pts, mid_idx, a_outer, a_inner, da = ear_geom(side)
        r_white_base = r * 0.99            # 原版白底半径（贴原版头圆）
        a_ws = a_outer + da * 0.12         # 两侧各内收 12%，白耳整体小一号
        a_we = a_inner - da * 0.12
        n_w = 12
        orig_base = [(cx + r_white_base * _math.cos(a_ws + (a_we - a_ws) * (i / n_w)),
                      head_cy + r_white_base * _math.sin(a_ws + (a_we - a_ws) * (i / n_w)))
                     for i in range(n_w + 1)]
        a_mid = a_ws + (a_we - a_ws) * 0.5
        r_wtip = r * 1.45                  # 白尖半径，收尖朝耳尖
        wtip = (cx + r_wtip * _math.cos(a_mid), head_cy + r_wtip * _math.sin(a_mid))

        if head_k > 1.0:
            # 放大版：基底两端沿 白尖→原版基底 方向求交，贴到放大头圆 (cx,hh_big,rh_big)
            p_s = _ray_circle_hit(wtip, orig_base[0], (cx, hh_big), rh_big)
            p_e = _ray_circle_hit(wtip, orig_base[-1], (cx, hh_big), rh_big)
            if p_s is not None and p_e is not None:
                # 基底弧沿放大头圆：两端相对放大圆心的角度，沿耳根方向插值
                a_sb = _math.atan2(p_s[1] - hh_big, p_s[0] - cx)
                a_eb = _math.atan2(p_e[1] - hh_big, p_e[0] - cx)
                d_b = a_eb - a_sb
                while d_b > _math.pi: d_b -= 2 * _math.pi
                while d_b < -_math.pi: d_b += 2 * _math.pi
                base_arc = [(cx + rh_big * _math.cos(a_sb + d_b * (i / n_w)),
                             hh_big + rh_big * _math.sin(a_sb + d_b * (i / n_w)))
                            for i in range(n_w + 1)]
            else:
                base_arc = orig_base
        else:
            base_arc = orig_base

        pts = _round_tip([wtip] + base_arc, 0, _r0 * 0.06)
        ear_mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(ear_mask).polygon(pts, fill=255)
        ear_grad = Image.new("RGBA", (size, size), HOLE)
        egd = ImageDraw.Draw(ear_grad)
        for yy in range(int(size)):
            k = yy / size
            r_c = int(255 * (1 - k) + 243 * k)
            g_c = int(255 * (1 - k) + 246 * k)
            b_c = int(255 * (1 - k) + 252 * k)
            egd.line([(0, yy), (size, yy)], fill=(r_c, g_c, b_c, 255))
        layer.paste(ear_grad, (0, 0), ear_mask)

    # 白楔形内耳画完，恢复头部放大参数用于脸部五官
    r = _r0 * head_k
    head_cy = _cy0 - _r0 * (head_k - 1.0)
    hx, hy = cx - r, head_cy - r

    # 主光高光（左上大面积柔光）
    spec = Image.new("RGBA", (size, size), HOLE)
    ImageDraw.Draw(spec).ellipse([cx - r * 0.60, hy + r * 0.05,
                                   cx + r * 0.10, hy + r * 0.65], fill=(255, 255, 255, 100))
    spec = spec.filter(ImageFilter.GaussianBlur(radius=r * 0.20))
    layer.alpha_composite(spec)

    # 底部暗边
    rim = Image.new("RGBA", (size, size), HOLE)
    ImageDraw.Draw(rim).arc([hx, hy, hx + 2 * r, hy + 2 * r],
                             start=20, end=160, fill=(10, 60, 70, 130), width=int(r * 0.10))
    rim = rim.filter(ImageFilter.GaussianBlur(radius=r * 0.06))
    layer.alpha_composite(rim)

    # ===== 奶白脸盘（纯白 + 极淡投影浮起感）=====
    face_cy = head_cy + r * 0.18
    face_box = [cx - r * 0.70, face_cy - r * 0.55,
                cx + r * 0.70, face_cy + r * 0.62]
    # 脸盘投影（淡灰偏移）
    face_sh = Image.new("RGBA", (size, size), HOLE)
    ImageDraw.Draw(face_sh).ellipse([face_box[0] + r * 0.015, face_box[1] + r * 0.02,
                                      face_box[2] + r * 0.015, face_box[3] + r * 0.02],
                                     fill=(0, 40, 50, 40))
    face_sh = face_sh.filter(ImageFilter.GaussianBlur(radius=r * 0.04))
    layer.alpha_composite(face_sh)
    d.ellipse(face_box, fill=CAT_FACE)
    # 脸瓷面柔光（上半部分微妙高光，瓷面质感，与猫头光泽统一）
    face_gloss = Image.new("RGBA", (size, size), HOLE)
    ImageDraw.Draw(face_gloss).ellipse([cx - r * 0.55, face_cy - r * 0.50,
                                          cx + r * 0.10, face_cy - r * 0.05],
                                         fill=(255, 255, 255, 35))
    face_gloss = face_gloss.filter(ImageFilter.GaussianBlur(radius=r * 0.10))
    layer.alpha_composite(face_gloss)

    # 大圆眼（low-poly 眼睛设计元素）：纯白大眼白 + 大黑瞳 + 左上单一高光点
    # 说明：去掉彩色虹膜 / 瞳孔月牙 / 副高光；眼白较原版略放大，浅奶白脸盘上保留一圈细灰描边。
    eye_y = face_cy - r * 0.10
    eye_dx, eye_R = r * 0.375, r * 0.205
    pupil_R = eye_R * 0.70
    for ex in (cx - eye_dx, cx + eye_dx):
        # 细灰描边（保证浅脸盘上眼白轮廓可读）
        d.ellipse([ex - eye_R - 1, eye_y - eye_R - 1,
                   ex + eye_R + 1, eye_y + eye_R + 1],
                  fill=(206, 212, 222, 255))
        # 纯白大眼白（无彩色虹膜）
        d.ellipse([ex - eye_R, eye_y - eye_R, ex + eye_R, eye_y + eye_R],
                  fill=(255, 255, 255, 255))
        # 大黑瞳
        d.ellipse([ex - pupil_R, eye_y - pupil_R, ex + pupil_R, eye_y + pupil_R],
                  fill=(13, 15, 32, 255))
        # 单一高光点（左上，加大更有神，完整落在瞳孔内）
        hl_r = eye_R * 0.25
        d.ellipse([ex - eye_R * 0.30 - hl_r, eye_y - eye_R * 0.30 - hl_r,
                   ex - eye_R * 0.30 + hl_r, eye_y - eye_R * 0.30 + hl_r],
                  fill=(255, 255, 255, 255))

    # 淡粉腮红（柔光，两颊）
    for _sg in (-1, 1):
        _bl = Image.new("RGBA", (size, size), HOLE)
        _bd = ImageDraw.Draw(_bl)
        _bx, _by, _br = cx + _sg * r * 0.56, face_cy + r * 0.14, r * 0.135
        _bd.ellipse([_bx - _br, _by - _br, _bx + _br, _by + _br], fill=(255, 150, 172, 115))
        _bl = _bl.filter(ImageFilter.GaussianBlur(r * 0.05))
        layer.alpha_composite(_bl)

    # 粉鼻（圆润水滴椭圆，日系Q版，与闭眼表情搭配）
    nose_y = face_cy + r * 0.10
    nw = r * 0.105
    d.ellipse([cx - nw, nose_y - nw * 0.25, cx + nw, nose_y + nw * 1.1], fill=CAT_NOSE)
    # 鼻尖水滴高光（两点+细线，湿润鼻头质感）
    d.ellipse([cx - nw * 0.52, nose_y + nw * 0.00,
               cx - nw * 0.14, nose_y + nw * 0.34], fill=(255, 255, 255, 240))
    d.ellipse([cx + nw * 0.04, nose_y + nw * 0.16,
               cx + nw * 0.30, nose_y + nw * 0.40], fill=(255, 255, 255, 180))
    d.line([(cx - nw * 0.40, nose_y + nw * 0.52), (cx + nw * 0.40, nose_y + nw * 0.52)],
           fill=(255, 255, 255, 120), width=max(1, int(nw * 0.12)))
    # 鼻头底部暗影弧（增强水滴鼻立体感）
    d.arc([cx - nw, nose_y + nw * 0.10, cx + nw, nose_y + nw * 1.30],
          start=20, end=160, fill=(205, 90, 110, 140),
          width=max(1, int(nw * 0.21)))

    # 三瓣嘴（中间竖线 + 左右圆润弧，日系Q版）
    mouth_cy = nose_y + nw * 1.3
    d.line([(cx, mouth_cy), (cx, mouth_cy + nw * 0.6)],
           fill=CAT_DARK, width=int(size * 0.010))
    mw = nw * 1.5
    d.arc([cx - mw, mouth_cy - nw * 0.1, cx, mouth_cy + nw * 1.0], start=10, end=170,
          fill=CAT_DARK, width=int(size * 0.012))
    d.arc([cx, mouth_cy - nw * 0.1, cx + mw, mouth_cy + nw * 1.0], start=10, end=170,
          fill=CAT_DARK, width=int(size * 0.012))
    # 嘴角微笑影（极淡粉弧，三瓣嘴更立体）
    smile_sh = Image.new("RGBA", (size, size), HOLE)
    ssd = ImageDraw.Draw(smile_sh)
    ssd.arc([cx - mw * 1.25, mouth_cy - nw * 0.2, cx - mw * 0.15, mouth_cy + nw * 1.15],
            start=20, end=160, fill=(232, 165, 175, 55), width=max(1, int(nw * 0.30)))
    ssd.arc([cx + mw * 0.15, mouth_cy - nw * 0.2, cx + mw * 1.25, mouth_cy + nw * 1.15],
            start=20, end=160, fill=(232, 165, 175, 55), width=max(1, int(nw * 0.30)))
    smile_sh = smile_sh.filter(ImageFilter.GaussianBlur(radius=nw * 0.25))
    layer.alpha_composite(smile_sh)
    # 三瓣嘴微笑收尾（两侧嘴角向外上方微翘，表情更温和）
    for sgn in (-1, 1):
        bx = cx + sgn * mw * 0.55
        by = mouth_cy + nw * 0.35
        d.line([(bx, by), (bx + sgn * max(2, int(nw * 0.36)), by - max(2, int(nw * 0.36)))],
               fill=CAT_DARK, width=max(1, int(nw * 0.21)))

    # 胡须（三长三短，白色光泽感：根部加粗 + 轻微上扬弧度 + 三层叠加）
    whisker_rows = [
        (-0.10, 0.32),   # 上：最长
        (-0.02, 0.26),   # 中：中等
        (0.06, 0.20),    # 下：最短
    ]
    whisker_w = int(size * 0.008)
    root_w = max(1, int(whisker_w * 1.4))  # 根部加粗
    for dy, length in whisker_rows:
        yy = face_cy + r * dy
        ang = r * dy * 1.4
        for side in (-1, 1):
            x_start = cx + side * r * 0.62
            x_end = x_start + side * r * length
            # 轻微上扬：终点 y 上移
            y_end = yy + ang - r * 0.03
            # 分段点（根部 35% 更粗，尖部 65% 正常）
            x_mid = x_start + (x_end - x_start) * 0.35
            y_mid = yy + (y_end - yy) * 0.35
            # 底层：淡灰阴影（右下偏移，增加立体感）
            d.line([(x_start + 1, yy + 1), (x_mid + 1, y_mid + 1)],
                   fill=(180, 190, 210, 100), width=root_w)
            d.line([(x_mid + 1, y_mid + 1), (x_end + 1, y_end + 1)],
                   fill=(180, 190, 210, 100), width=whisker_w)
            # 中层：白色主体
            d.line([(x_start, yy), (x_mid, y_mid)],
                   fill=(255, 255, 255, 235), width=root_w)
            d.line([(x_mid, y_mid), (x_end, y_end)],
                   fill=(255, 255, 255, 235), width=whisker_w)
            # 顶层：纯白高光（上方偏移，更细，增加光泽感）
            hl_w = max(1, whisker_w - 1)
            d.line([(x_start, yy - 1), (x_mid, y_mid - 1)],
                   fill=(255, 255, 255, 255), width=max(1, root_w - 1))
            d.line([(x_mid, y_mid - 1), (x_end, y_end - 1)],
                   fill=(255, 255, 255, 255), width=hl_w)

    # 项圈/铃铛保持原版尺寸与原位，还原 (r, head_cy)
    r, head_cy = _r0, _cy0

    # ===== 项圈（绿茶色渐变，明亮清新，与冰川蓝猫头形成冷暖对比）=====
    collar_cy = head_cy + r * 0.82
    collar_rx = r * 0.76
    collar_ry = r * 0.30
    # 横向渐变：中间绿茶高光 -> 两侧深绿茶
    collar_grad = Image.new("RGBA", (size, size), HOLE)
    cgd = ImageDraw.Draw(collar_grad)
    for xx in range(int(size)):
        k = abs(xx - cx) / (collar_rx * 1.1)
        k = min(1.0, k)
        cr = int(28 * (1 - k) + 6 * k)
        cg_g = int(200 * (1 - k) + 158 * k)
        cb = int(108 * (1 - k) + 80 * k)
        cgd.line([(xx, 0), (xx, size)], fill=(cr, cg_g, cb, 255))
    collar_mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(collar_mask).arc([cx - collar_rx, collar_cy - collar_ry,
                                      cx + collar_rx, collar_cy + collar_ry * 1.6],
                                     start=20, end=160, fill=255, width=int(r * 0.16))
    layer.paste(collar_grad, (0, 0), collar_mask)
    # 金属高光带
    band_hl = Image.new("RGBA", (size, size), HOLE)
    ImageDraw.Draw(band_hl).arc([cx - collar_rx * 0.85, collar_cy - collar_ry * 0.7,
                                  cx + collar_rx * 0.85, collar_cy + collar_ry * 1.3],
                                 start=30, end=150, fill=(255, 255, 255, 160),
                                 width=max(1, int(r * 0.03)))
    band_hl = band_hl.filter(ImageFilter.GaussianBlur(radius=r * 0.02))
    layer.alpha_composite(band_hl)
    # 项圈两端金色铆钉（还原：深色描边 + 金底 + 高光，绿底上醒目）
    for side in (-1, 1):
        rx = cx + side * collar_rx * 0.95
        ry = collar_cy + collar_ry * 0.30
        d.ellipse([rx - r * 0.062, ry - r * 0.062,
                   rx + r * 0.062, ry + r * 0.062], fill=(150, 95, 0, 255))
        d.ellipse([rx - r * 0.055, ry - r * 0.055,
                   rx + r * 0.055, ry + r * 0.055], fill=(252, 198, 38, 255))
        d.ellipse([rx - r * 0.028, ry - r * 0.028,
                   rx + r * 0.028, ry + r * 0.028], fill=(255, 230, 120, 255))

    # ===== 金铃铛（金属质感：尖锐高光点 + 底部暗弧）=====
    bell_cx, bell_cy = cx, head_cy + r * 0.99
    bell_r = r * 0.12
    # 铃铛挂环（金色椭圆连接项圈）
    d.ellipse([bell_cx - bell_r * 0.20, bell_cy - bell_r * 1.15,
               bell_cx + bell_r * 0.20, bell_cy - bell_r * 0.78],
              fill=(200, 150, 20, 255))
    # 铃铛投影落在项圈上
    bell_sh = Image.new("RGBA", (size, size), HOLE)
    ImageDraw.Draw(bell_sh).ellipse([bell_cx - bell_r * 0.9, bell_cy - bell_r * 0.9 + bell_r * 0.3,
                                      bell_cx + bell_r * 0.9, bell_cy + bell_r * 0.9 + bell_r * 0.3],
                                     fill=(120, 60, 0, 60))
    bell_sh = bell_sh.filter(ImageFilter.GaussianBlur(radius=bell_r * 0.3))
    layer.alpha_composite(bell_sh)
    # 铃铛本体
    d.ellipse([bell_cx - bell_r, bell_cy - bell_r,
               bell_cx + bell_r, bell_cy + bell_r], fill=CAT_BELL)
    # 底部暗弧
    bell_dark = Image.new("RGBA", (size, size), HOLE)
    ImageDraw.Draw(bell_dark).arc([bell_cx - bell_r, bell_cy - bell_r,
                                   bell_cx + bell_r, bell_cy + bell_r],
                                  start=20, end=160, fill=CAT_BELL_DARK,
                                  width=max(1, int(bell_r * 0.25)))
    bell_dark = bell_dark.filter(ImageFilter.GaussianBlur(radius=bell_r * 0.15))
    layer.alpha_composite(bell_dark)
    # 尖锐高光点（两点式金属感）
    d.ellipse([bell_cx - bell_r * 0.48, bell_cy - bell_r * 0.55,
               bell_cx - bell_r * 0.16, bell_cy - bell_r * 0.23],
              fill=CAT_BELL_HI1)
    d.ellipse([bell_cx + bell_r * 0.08, bell_cy - bell_r * 0.45,
               bell_cx + bell_r * 0.28, bell_cy - bell_r * 0.27],
              fill=CAT_BELL_HI2)
    # 铃铛金属光泽弧（顶部受光弧，增强金属质感）
    d.arc([bell_cx - bell_r * 0.75, bell_cy - bell_r * 0.95,
           bell_cx + bell_r * 0.75, bell_cy + bell_r * 0.55],
          start=200, end=340, fill=CAT_BELL_ARC, width=max(1, int(bell_r * 0.09)))
    # 中缝（随球体弧度微弯）和锤
    d.arc([bell_cx - bell_r * 0.7, bell_cy - bell_r * 0.35,
           bell_cx + bell_r * 0.7, bell_cy + bell_r * 0.35],
          start=0, end=180, fill=CAT_BELL_SLOT, width=max(1, int(size * 0.005)))
    d.ellipse([bell_cx - bell_r * 0.15, bell_cy + bell_r * 0.05,
               bell_cx + bell_r * 0.15, bell_cy + bell_r * 0.35], fill=CAT_BELL_SLOT)

    # === 铃铛声波（两侧红色短弧，暗示「叮当响」）===
    for side in (-1, 1):
        for k, rr in enumerate((1.35, 1.70)):
            off = bell_r * rr
            arc = Image.new("RGBA", (size, size), HOLE)
            ImageDraw.Draw(arc).arc(
                [bell_cx - off, bell_cy - off, bell_cx + off, bell_cy + off],
                start=(-60 if side > 0 else 240),
                end=(-30 + k * 15 if side > 0 else 300 - k * 15),
                fill=(CAT_BELL_WAVE[0], CAT_BELL_WAVE[1], CAT_BELL_WAVE[2], 160 - k * 70),
                width=max(1, int(bell_r * 0.14)))
            layer.alpha_composite(arc)

    return layer


def draw_cat_silhouette(size):
    """猫头纯白剪影（通知栏 / monochrome 用，系统要求纯白透明）。

    原版不放大猫头（head_k=1.0）：耳朵原版、头圆原版半径、下巴原位。
    """
    layer = Image.new("RGBA", (size, size), HOLE)
    d = ImageDraw.Draw(layer)
    cx = size * 0.5
    r = size * 0.25
    head_cy = size * 0.5 + r * 0.08
    hx, hy = cx - r, head_cy - r
    for side in (-1, 1):
        # 与 draw_cat 一致：耳根投影到头圆、底边沿头圆弧，去掉外侧小凸角
        if side < 0:
            tip = (cx - r * 1.24, head_cy - r * 1.15)
            outer_raw = (cx - r * 0.96, head_cy - r * 0.45)
            inner_raw = (cx - r * 0.46, head_cy - r * 0.78)
        else:
            tip = (cx + r * 1.24, head_cy - r * 1.15)
            outer_raw = (cx + r * 0.96, head_cy - r * 0.45)
            inner_raw = (cx + r * 0.46, head_cy - r * 0.78)
        def _proj(pt):
            dx = pt[0] - cx; dy = pt[1] - head_cy
            dist = _math.hypot(dx, dy)
            return (cx + dx * r / dist, head_cy + dy * r / dist)
        outer = _proj(outer_raw); inner = _proj(inner_raw)
        a_outer = _math.atan2(outer[1] - head_cy, outer[0] - cx)
        a_inner = _math.atan2(inner[1] - head_cy, inner[0] - cx)
        da = a_inner - a_outer
        while da > _math.pi: da -= 2 * _math.pi
        while da < -_math.pi: da += 2 * _math.pi
        arc = [(cx + r * _math.cos(a_outer + da * (i / 16)),
                head_cy + r * _math.sin(a_outer + da * (i / 16))) for i in range(17)]
        pts = [tip] + arc
        # 只圆耳尖
        V = tip; A = arc[-1]; B = arc[0]
        vlen = _math.hypot(V[0] - A[0], V[1] - A[1]); alen = _math.hypot(V[0] - B[0], V[1] - B[1])
        rad = r * 0.10
        ra = min(rad, vlen * 0.5); rb = min(rad, alen * 0.5)
        P1 = (V[0] + (A[0] - V[0]) * ra / vlen, V[1] + (A[1] - V[1]) * ra / vlen)
        P2 = (V[0] + (B[0] - V[0]) * rb / alen, V[1] + (B[1] - V[1]) * rb / alen)
        rounded = []
        for s in range(13):
            t = s / 12
            rounded.append(((1 - t) * (1 - t) * P1[0] + 2 * (1 - t) * t * V[0] + t * t * P2[0],
                            (1 - t) * (1 - t) * P1[1] + 2 * (1 - t) * t * V[1] + t * t * P2[1]))
        d.polygon(rounded + arc[1:], fill=WHITE)
    d.ellipse([hx, hy, hx + 2 * r, hy + 2 * r], fill=WHITE)
    return layer


def vector_cat(color="#FFFFFF", size_dp=108):
    """猫头剪影的 VectorDrawable（圆头 + 两耳，耳根沿头圆弧），用于 adaptive 前景 / monochrome / 通知。

    原版不放大猫头（head_k=1.0）：耳朵原版 rr/cy，头圆原版半径 rr。
    """
    vp = VIEWPORT
    cx, cy = vp * 0.5, vp * 0.5 + vp * 0.0224
    rr = vp * 0.25

    def _ear_path(side):
        if side < 0:
            tip = (cx - rr * 1.24, cy - rr * 1.15)
            outer_raw = (cx - rr * 0.96, cy - rr * 0.45)
            inner_raw = (cx - rr * 0.46, cy - rr * 0.78)
        else:
            tip = (cx + rr * 1.24, cy - rr * 1.15)
            outer_raw = (cx + rr * 0.96, cy - rr * 0.45)
            inner_raw = (cx + rr * 0.46, cy - rr * 0.78)
        def _proj(pt):
            dx = pt[0] - cx; dy = pt[1] - cy
            dist = _math.hypot(dx, dy)
            return (cx + dx * rr / dist, cy + dy * rr / dist)
        outer = _proj(outer_raw); inner = _proj(inner_raw)
        # tip -> outer -> 沿头圆弧 -> inner -> 回 tip
        return (f"M{_p(tip[0])},{_p(tip[1])}"
                f"L{_p(outer[0])},{_p(outer[1])}"
                f"A{_p(rr)},{_p(rr)} 0 0,1 {_p(inner[0])},{_p(inner[1])}z")

    le = _ear_path(-1)
    re_ = _ear_path(1)
    # 头圆
    head = (f"M{_p(cx)},{_p(cy - rr)}"
            f"A{_p(rr)},{_p(rr)} 0 1 1 {_p(cx)},{_p(cy + rr)}"
            f"A{_p(rr)},{_p(rr)} 0 1 1 {_p(cx)},{_p(cy - rr)}z")
    return f"""<?xml version="1.0" encoding="utf-8"?>
<!-- 由 local_customize.py 生成，请勿手工编辑 -->
<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="{size_dp}dp"
    android:height="{size_dp}dp"
    android:viewportWidth="{vp}"
    android:viewportHeight="{vp}">
    <path android:fillColor="{color}" android:pathData="{le}" />
    <path android:fillColor="{color}" android:pathData="{re_}" />
    <path android:fillColor="{color}" android:pathData="{head}" />
</vector>
"""


def _bokeh_and_vignette(img):
    """在渐变背景上叠加淡白色 bokeh 光斑和右下角暗角。"""
    w, h = img.size
    bokeh = Image.new("RGBA", (w, h), HOLE)
    bd = ImageDraw.Draw(bokeh)
    # 左上角大光斑
    bd.ellipse([-w * 0.1, -h * 0.15, w * 0.35, h * 0.25], fill=(255, 255, 255, 18))
    # 右下角小光斑
    bd.ellipse([w * 0.75, h * 0.7, w * 1.05, h * 0.95], fill=(255, 255, 255, 12))
    bokeh = bokeh.filter(ImageFilter.GaussianBlur(radius=w * 0.06))
    img.alpha_composite(bokeh)
    # 右下角暗角
    vig = Image.new("RGBA", (w, h), HOLE)
    vd = ImageDraw.Draw(vig)
    vd.pieslice([w * 0.5, h * 0.5, w * 1.6, h * 1.6], start=180, end=360,
                fill=(40, 0, 60, 35))
    vig = vig.filter(ImageFilter.GaussianBlur(radius=w * 0.15))
    img.alpha_composite(vig)


def _exact_centered(tile, W, H, thr=CAT_KEEP_ALPHA):
    """把透明底 tile 的实体内容(alpha>=thr)严格居中到 W×H，返回新 RGBA。
    整数像素下若画布与实体宽/高奇偶不一致则无法均分，此时对 tile 做 1px 微缩放
    （视觉不可察）对齐奇偶，再贴入，使左右、上下边距完全相等、中心偏移为 0。"""
    def _bbox(im):
        return im.split()[3].point(lambda v: v if v >= thr else 0).getbbox()
    t = tile
    for _ in range(4):
        b = _bbox(t)
        if b is None:
            return Image.new("RGBA", (W, H), HOLE)
        bw, bh = b[2] - b[0], b[3] - b[1]
        if (W - bw) % 2 == 0 and (H - bh) % 2 == 0:
            break
        if (W - bw) % 2:
            t = t.resize((t.width + 1, t.height), Image.LANCZOS)
        if (H - bh) % 2:
            t = t.resize((t.width, t.height + 1), Image.LANCZOS)
    b = _bbox(t)
    bw, bh = b[2] - b[0], b[3] - b[1]
    out = Image.new("RGBA", (W, H), HOLE)
    out.alpha_composite(t, ((W - bw) // 2 - b[0], (H - bh) // 2 - b[1]))
    return out


def _place_bottom_gap(tile, W, H, gap_frac=0.03, safe_r_frac=None, thr=CAT_KEEP_ALPHA):
    """将已居中的猫整体下移，使绿项圈最下缘(整猫最低像素)到底部边界留 gap_frac*H 缝隙。
    safe_r_frac: 自适应前景时底部边界是安全圆(半径=safe_r_frac*H)，否则是画布底边(y=H)。
    只下移不上升；若猫已比目标更靠近底边则保持原样。返回新 RGBA。"""
    b = tile.split()[3].point(lambda v: v if v >= thr else 0).getbbox()
    if b is None:
        return tile
    current_bottom = b[3]
    boundary_bottom = (H / 2 + safe_r_frac * H) if safe_r_frac else H
    target_bottom = boundary_bottom - gap_frac * H
    shift = int(round(target_bottom - current_bottom))
    if shift <= 0:
        return tile
    out = Image.new("RGBA", (W, H), HOLE)
    out.alpha_composite(tile, (0, shift))
    return out


_FU_FONT_CACHE = {}
_FU_FONT_WARNED = False
# 中文粗体候选字体：按平台依次尝试，取第一个可用的。
# 原实现只写死一个 Linux 路径，在 Windows / macOS 上 truetype 必然抛异常被吞掉，
# 结果是项圈上的「福」字静默消失、且一句提示都没有，排查起来很费劲。
_FU_FONT_CANDIDATES = (
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",       # Linux (Noto CJK)
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Bold.otf",
    "/System/Library/Fonts/PingFang.ttc",                        # macOS
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",                               # Windows 微软雅黑 Bold
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",                               # Windows 黑体
)


def _get_fu_font(size):
    """返回指定字号的中文粗体字体（用于项圈「福」字），按字号缓存；不可用时返回 None。"""
    global _FU_FONT_WARNED
    size = max(8, int(size))
    if size in _FU_FONT_CACHE:
        return _FU_FONT_CACHE[size]
    f = None
    try:
        from PIL import ImageFont
        for _path in _FU_FONT_CANDIDATES:
            if not os.path.exists(_path):
                continue
            try:
                f = ImageFont.truetype(_path, size)
                break
            except Exception:
                continue
    except Exception:
        f = None
    if f is None and not _FU_FONT_WARNED:
        _FU_FONT_WARNED = True
        print("[WARN] 未找到可用的中文粗体字体，项圈「福」字将省略；"
              "可安装 Noto Sans CJK（Linux: fonts-noto-cjk）或手动补充字体路径。")
    _FU_FONT_CACHE[size] = f
    return f


# ===== 图标猫"填满适配"：最大化填满画布 + 统一缝隙（不要求几何居中）=====
# 思路：高清猫紧裁并预乘（透明区RGB清零，防缩放外溢）；取外轮廓像素精确评估；
# 对每个形状二分求最大缩放，再在可行纵向偏移内取"耳侧缝隙≈项圈侧缝隙"的均衡点。
_CAT_FILL_CACHE = {}


def _cat_fill_tile(head_k=1.12):
    """返回 (实体猫紧裁tile RGBA, (ux,uy) 归一化外轮廓点)。按 head_k 分别缓存。"""
    cache_key = round(head_k, 4)
    if cache_key in _CAT_FILL_CACHE:
        return _CAT_FILL_CACHE[cache_key]
    base = 2048
    big = draw_cat(base, head_k=head_k)
    fa = np.asarray(big.split()[3])
    solid = fa >= CAT_KEEP_ALPHA
    yy, xx = np.where(solid)
    x0, x1 = int(xx.min()), int(xx.max()) + 1
    y0, y1 = int(yy.min()), int(yy.max()) + 1
    tile = big.crop((x0, y0, x1, y1))
    # 预乘：低 alpha 区 RGB 清零，避免 LANCZOS 缩放时耳尖色外溢成假边
    arr = np.asarray(tile).astype(float)
    a = (arr[..., 3] >= CAT_KEEP_ALPHA).astype(float)
    arr[..., 0] *= a; arr[..., 1] *= a; arr[..., 2] *= a; arr[..., 3] *= a
    tile = Image.fromarray(arr.astype("uint8"), "RGBA")
    TW, TH = tile.size
    ts = np.asarray(tile.split()[3]) >= CAT_KEEP_ALPHA
    from PIL import ImageFilter as _IF
    er = np.asarray(Image.fromarray((ts * 255).astype("uint8")).filter(_IF.MinFilter(5))) > 0
    cont = ts & (~er)
    top_x = np.where(ts[0, :])[0]; bot_x = np.where(ts[-1, :])[0]
    lef_y = np.where(ts[:, 0])[0]; rig_y = np.where(ts[:, -1])[0]
    EX = np.concatenate([np.where(cont)[1], top_x, bot_x,
                         np.full_like(lef_y, 0), np.full_like(rig_y, TW - 1)])
    EY = np.concatenate([np.where(cont)[0], np.full_like(top_x, 0),
                         np.full_like(bot_x, TH - 1), lef_y, rig_y])
    ux = (EX + 0.5) / TW
    uy = (EY + 0.5) / TH
    _CAT_FILL_CACHE[cache_key] = (tile, (ux, uy))
    return tile, (ux, uy)


def _fill_y_span(kind, W, H, X, G, radius_ratio=0.22, safe_ratio=1.0 / 3.0):
    """画布 X 处，形状内缩 G 后允许的 Y 区间 (Ylo,Yhi)；不可行返回 None。"""
    if kind == "circle":
        R = W / 2.0; cx = W / 2.0; dx = X - cx; rr = R - G
        if abs(dx) > rr:
            return None
        d = _math.sqrt(max(0.0, rr * rr - dx * dx))
        return (cx - d, cx + d)
    if kind == "safe_circle":
        R = W * safe_ratio; cx = W / 2.0; cy = H / 2.0; dx = X - cx; rr = R - G
        if abs(dx) > rr:
            return None
        d = _math.sqrt(max(0.0, rr * rr - dx * dx))
        return (cy - d, cy + d)
    if kind == "rect":
        if not (G <= X <= W - G):
            return None
        return (G, H - G)
    if kind == "rounded":
        r0 = radius_ratio * W; ri = max(0.0, r0 - G)
        L, T, Rt, B = G, G, W - G, H - G
        if X < L + ri:
            qx = L + ri
        elif X > Rt - ri:
            qx = Rt - ri
        else:
            return (T, B)
        dx = abs(X - qx)
        if dx > ri:
            return None
        dy = _math.sqrt(max(0.0, ri * ri - dx * dx))
        return (T + ri - dy, B - ri + dy)
    raise ValueError(kind)


def _fill_oy_interval(kind, W, H, s, G, radius_ratio, ux, uy, TW, TH, safe_ratio=1.0 / 3.0):
    """给定缩放 s，返回可行纵向偏移 oy 区间；不可行返回 None。"""
    lo, hi = -1e9, 1e9
    for i in range(len(ux)):
        X = W / 2.0 + (ux[i] - 0.5) * TW * s
        Ydev = (uy[i] - 0.5) * TH * s
        span = _fill_y_span(kind, W, H, X, G, radius_ratio, safe_ratio)
        if span is None:
            return None
        Ylo, Yhi = span
        lo = max(lo, Ylo - H / 2.0 - Ydev)
        hi = min(hi, Yhi - H / 2.0 - Ydev)
        if lo > hi + 1e-6:
            return None
    return (lo, hi)


def _fill_clear_side(kind, W, H, s, oy, G, radius_ratio, ux, uy, TW, TH, top,
                     safe_ratio=1.0 / 3.0):
    """上半(耳)/下半(项圈)轮廓点到形状边界的最小间隙。"""
    worst = 1e9
    for i in range(len(ux)):
        is_top = uy[i] < 0.5
        if is_top != top:
            continue
        X = W / 2.0 + (ux[i] - 0.5) * TW * s
        Y = H / 2.0 + (uy[i] - 0.5) * TH * s + oy
        if kind == "circle":
            c = W / 2.0 - _math.hypot(X - W / 2.0, Y - H / 2.0)
        elif kind == "safe_circle":
            c = W * safe_ratio - _math.hypot(X - W / 2.0, Y - H / 2.0)
        elif kind == "rect":
            c = min(X, W - X, Y, H - Y)
        elif kind == "rounded":
            r = radius_ratio * W
            dx = max(abs(X - W / 2.0) - (W / 2.0 - r), 0.0)
            dy = max(abs(Y - H / 2.0) - (H / 2.0 - r), 0.0)
            c = r - _math.hypot(dx, dy)
        else:
            c = 0.0
        worst = min(worst, c)
    return worst


def place_cat_fill(W, H, kind="rounded", radius_ratio=0.22, gap_frac=8 / 512,
                   head_k=1.12, lift_frac=0.0, safe_ratio=1.0 / 3.0):
    """把猫以"最大化填满 + 耳/领缝隙均衡"放入 W×H 画布，返回透明底 RGBA。
    kind: circle / rounded / rect(方形或横幅) / safe_circle(自适应安全圆)。
    gap_frac: 缝隙占短边的比例（随画布尺寸等比缩放；越小猫越满）。
    head_k: 头部放大系数（1.12=手机版放大，1.0=TV版/其他原版不放大）。
    lift_frac: 均衡点确定后额外整体上移量占短边的比例（手机版 launcher 视觉上移，
               默认 0=不上移）。为避免斜上方耳尖触边，上移时会自动按比例极轻微
               缩小，保证耳尖四周仍留安全余量——耳朵完整、绝不超出画布。

    不要求几何严格居中：先二分求最大缩放（任意纵向偏移可行），再在可行偏移区间内
    取"耳侧最小缝隙≈项圈侧最小缝隙"的均衡点；若指定 lift_frac，则固定上移后的
    目标位置并重新求该位置下的最大缩放（轻微缩小），使整只猫从耳尖到绿项圈尽量
    占满画布，同时四周留缝不触边。
    safe_ratio: 仅 kind="safe_circle" 有效，目标安全圆半径占边长比例（默认 1/3，
               对应圆形裁切可见半径）；调大可让自适应前景猫放大、填满圆角方形画布。"""
    tile, (ux, uy) = _cat_fill_tile(head_k=head_k)
    TW, TH = tile.size
    gap = gap_frac * min(W, H)
    G = gap + 2.0  # 2px 重采样安全余量
    # 1) 二分求最大可行缩放（任意 oy）
    lo, hi = 0.0, max(W / TW, H / TH) * 2.5
    for _ in range(60):
        mid = (lo + hi) / 2.0
        if _fill_oy_interval(kind, W, H, mid, G, radius_ratio, ux, uy, TW, TH, safe_ratio) is not None:
            lo = mid
        else:
            hi = mid
    s = lo
    rng = _fill_oy_interval(kind, W, H, s, G, radius_ratio, ux, uy, TW, TH, safe_ratio)
    if rng is None:
        s = lo * 0.95
        rng = _fill_oy_interval(kind, W, H, s, G, radius_ratio, ux, uy, TW, TH, safe_ratio) or (0.0, 0.0)
    # 2) 在可行区间内取 oy 使耳侧与项圈侧到形状边界的最小缝隙均衡
    a, b = rng
    for _ in range(40):
        mid_oy = (a + b) / 2.0
        if _fill_clear_side(kind, W, H, s, mid_oy, G, radius_ratio, ux, uy, TW, TH, top=True, safe_ratio=safe_ratio) > \
           _fill_clear_side(kind, W, H, s, mid_oy, G, radius_ratio, ux, uy, TW, TH, top=False, safe_ratio=safe_ratio):
            a = mid_oy
        else:
            b = mid_oy
    oy = (a + b) / 2.0
    # 2b) 额外整体上移（手机版 launcher 视觉上移）。直接上移会让斜上方耳尖触边/被裁，
    #      因此固定目标 oy 后重新二分"该 oy 下的最大可行缩放"，以极轻微缩小给耳尖
    #      腾出空间，保证耳尖四周缝隙仍 >= G——耳朵完整、绝不超出画布。
    if lift_frac > 0.0:
        oy_target = oy - lift_frac * min(W, H)
        l2, h2 = 0.0, s
        for _ in range(60):
            m2 = (l2 + h2) / 2.0
            iv = _fill_oy_interval(kind, W, H, m2, G, radius_ratio, ux, uy, TW, TH, safe_ratio)
            if iv is not None and iv[0] - 1e-6 <= oy_target <= iv[1] + 1e-6:
                l2 = m2
            else:
                h2 = m2
        s = l2
        oy = oy_target
    # 3) SS 超采样渲染、居中、降采样
    nw = max(1, int(round(TW * s * SS)))
    nh = max(1, int(round(TH * s * SS)))
    ch = tile.resize((nw, nh), Image.LANCZOS)
    layer = Image.new("RGBA", (W * SS, H * SS), HOLE)
    px = int(round((W * SS - nw) / 2.0))
    py = int(round(H * SS / 2.0 + oy * SS - nh / 2.0))
    layer.alpha_composite(ch, (px, py))
    return layer.resize((W, H), Image.LANCZOS)


def render(size, shape="rounded", fill=FILL_LEGACY, radius_ratio=0.22,
           inset=None, badge=None, style="3d", head_k=1.12, lift_frac=0.0):
    """渲染完整图标。

    style: cat（卡通蓝猫头）/ 3d（高级立体浮雕字标）/ iphone17（带光影字标）。
    head_k: 头部放大系数（1.12=手机版 launcher 放大，1.0=playstore/logo/favicon 等原版不放大）。
    lift_frac: 猫整体上移量占短边比例（仅手机版 launcher 启用，耳朵不触边）。
    """
    if inset is None:
        inset = {"circle": GRAD_INSET_CIRCLE,
                 "rounded": GRAD_INSET_ROUNDED}.get(shape, GRAD_INSET_SQUARE)
    if badge is None:
        badge = size < WORDMARK_MIN_PX
    big = size * SS

    # 绘制流光渐变背景
    img = make_gradient(big, inset)
    img = add_iphone17_background_flare(img)
    # 背景 bokeh + 右下角暗角
    _bokeh_and_vignette(img)

    if style == "cat":
        # 背景先在 big 处裁切（边缘最干净）再降到 size
        if shape != "square":
            img.putalpha(_mask(big, shape, radius_ratio))
        img = img.resize((size, size), Image.LANCZOS)
        # 猫：填满适配——最大化但留统一缝隙，耳尖/项圈/两侧均不触边不裁切
        # head_k / lift_frac 由调用方控制：手机版 launcher 放大并轻微上移，其他原版不上移
        kind = {"circle": "circle", "rounded": "rounded", "square": "rect"}.get(shape, "rect")
        catf = place_cat_fill(size, size, kind=kind, radius_ratio=radius_ratio,
                              head_k=head_k, lift_frac=lift_frac)
        img.alpha_composite(catf)
        return img

    # 非 cat 风格：沿用原 big 合成→裁切→降采样路径
    if badge:
        img.alpha_composite(draw_badge(big))
    else:
        img.alpha_composite(draw_wordmark(big, fill, style=style))

    # 外形裁切
    if shape != "square":
        img.putalpha(_mask(big, shape, radius_ratio))
    return img.resize((size, size), Image.LANCZOS)
def render_banner(w, h, style="3d"):
    """Android TV banner 320x180。

    cat 风格 TV Banner 使用原版不放大猫头（head_k=1.0），与手机版 launcher 区分。
    """
    bw, bh = w * SS, h * SS
    img = make_gradient(max(bw, bh)).resize((bw, bh), Image.LANCZOS)
    img = add_iphone17_background_flare(img)

    if style == "cat":
        # 背景降到最终尺寸；猫填满适配（上下留缝、两侧自然留白、完整不裁切）
        # TV Banner 使用原版不放大猫头 head_k=1.0
        img = img.resize((w, h), Image.LANCZOS)
        catf = place_cat_fill(w, h, kind="rect", gap_frac=4 / 180, head_k=1.0)
        img.alpha_composite(catf)
        return img

    mark_box = int(bh * 0.62)
    mark = draw_wordmark(mark_box, 0.92, style=style)
    img.alpha_composite(mark, (int(bw * 0.075), int((bh - mark_box) / 2)))

    return img.resize((w, h), Image.LANCZOS)
def render_notification(size, style="3d"):
    """通知栏小图标：纯白扁平轮廓（系统强制要求纯白透明，必须保持扁平）。"""
    if style == "cat":
        sil = draw_cat_silhouette(size * SS).resize((size, size), Image.LANCZOS)
        return _exact_centered(sil, size, size)
    # 注意：draw_wordmark 在 fill=FILL_NOTIFY 时会强制输出纯白无阴影，style 参数不影响结果
    return draw_wordmark(size * SS, FILL_NOTIFY, style=style).resize((size, size),
                          Image.LANCZOS)
def render_cat_foreground(size, head_k=None, lift_frac=None, safe_ratio=None):
    """自适应图标前景：完整彩色猫（透明底），填满适配放入安全圆内。

    默认即“真机 launcher 自适应前景”参数（饱满且居中）：
      head_k=ADAPTIVE_HEAD_K(1.12) 头部放大；
      safe_ratio=ADAPTIVE_SAFE_RATIO(0.41) 目标安全圆半径比（占比约60.9%）；
      lift_frac=ADAPTIVE_FOREGROUND_LIFT 整体上移使视觉重心居中。
    SS=5 超采样再 LANCZOS 缩小，边缘锐利、不变形；耳尖留缝、绿项圈不被裁切。

    TV Banner 前景为横版，应显式传 head_k=1.0, safe_ratio=1/3, lift_frac=0.0。
    """
    if head_k is None:
        head_k = ADAPTIVE_HEAD_K
    if safe_ratio is None:
        safe_ratio = ADAPTIVE_SAFE_RATIO
    if lift_frac is None:
        lift_frac = ADAPTIVE_FOREGROUND_LIFT
    return place_cat_fill(size, size, kind="safe_circle", gap_frac=8 / 432,
                          head_k=head_k, lift_frac=lift_frac, safe_ratio=safe_ratio)
def _remove_if_exists(rel):
    """删除可能残留的旧资源文件（避免同名 XML 与 PNG 冲突）。"""
    path = os.path.join(REPO, rel)
    if os.path.exists(path):
        try:
            os.remove(path)
        except OSError:
            pass

def _purge_residual_foreground():
    """彻底清理所有可能残留的旧版白色剪影 XML（杜绝空白猫问题）。

    之前版本可能在 drawable/、drawable-anydpi/、drawable-v24/ 等目录写过
    ic_launcher_foreground.xml / ic_banner_foreground.xml。cat 风格改用 PNG 后，
    如果任何位置残留旧 XML，Android 资源解析可能优先选中它，导致空白白猫。
    """
    import glob as _glob
    patterns = [
        f"{MAIN_RES}/drawable*/ic_launcher_foreground.xml",
        "app/src/leanback/res/drawable*/ic_banner_foreground.xml",
    ]
    for pat in patterns:
        for f in _glob.glob(os.path.join(REPO, pat)):
            try:
                os.remove(f)
                print(f"  [clean] removed residual: {f}")
            except OSError:
                pass


def _purge_all_launcher_icons():
    """彻底清理所有 flavor 下残留的旧版启动器图标（确保更新后无旧图标残留）。

    清理范围：main/mobile/leanback 的所有 mipmap* 目录中的 ic_launcher* 与
    ic_banner* 文件（含 png/webp/xml 任意格式）。脚本随后会重新生成全部最新图标，
    因此先清空再写入是安全的，可杜绝：
      · 旧格式残留（如 ic_launcher_round.png 与新 .webp 并存导致资源解析歧义）
      · 旧密度目录残留
      · mobile/leanback flavor 私有 mipmap 覆盖 main 导致图标不更新
      · 旧自适应图标 XML 与新前景不匹配
    """
    import glob as _glob
    cleaned = 0
    for flavor in ("main", "mobile", "leanback"):
        for pat in (
            f"app/src/{flavor}/res/mipmap*/ic_launcher*",
            f"app/src/{flavor}/res/mipmap*/ic_banner*",
        ):
            for f in _glob.glob(os.path.join(REPO, pat)):
                try:
                    os.remove(f)
                    cleaned += 1
                except OSError:
                    pass
    if cleaned:
        print(f"  [clean] 已清理 {cleaned} 个旧版启动器图标残留文件")
# --- VectorDrawable 生成 ---
def _p(v):
    return f"{v:.2f}".rstrip("0").rstrip(".")
def wordmark_paths(fill):
    """返回 (顶面路径, 空, 空, 三角形路径)，坐标基于 512 视口。"""
    x0, y0, h = layout(VIEWPORT, fill)
    s = h * R_STEM
    t_bar_w = h * R_T_W
    t_bar_h = s
    t_stem_x = x0 + (t_bar_w - s) / 2
    t_stem_y = y0 + s
    t_stem_h = h - s
    j_x = x0 + h * (R_T_W + R_GAP)
    j_stem_w = h * 0.32
    # 计算圆点：顶部与 T 平齐
    j_dot_r = j_stem_w * 0.57
    j_dot_cx = j_x + j_stem_w / 2
    j_dot_cy = y0 + j_dot_r
    # J 竖干缩短，底部对齐
    gap = s * 0.15
    j_stem_y = j_dot_cy + j_dot_r + gap
    j_stem_h = (y0 + h) - j_stem_y
    # 钩子
    hook_w = j_stem_w * 0.9
    hook_h = j_stem_w * 0.55
    hook_x = j_x - hook_w
    hook_y = y0 + h - hook_h
    # === 视觉重心绝对居中修正 ===
    real_left = min(x0, hook_x)
    real_right = max(x0 + t_bar_w, j_x + j_stem_w)
    real_w = real_right - real_left
    t_center = x0 + (t_bar_w / 2)
    j_center = (hook_x + (j_x + j_stem_w)) / 2
    visual_center = (t_center + j_center) / 2
    physical_center = real_left + real_w / 2
    visual_offset = visual_center - physical_center
    shift_x = (VIEWPORT - real_w) / 2 - real_left - visual_offset
    x0 += shift_x
    t_stem_x += shift_x
    j_x += shift_x
    hook_x += shift_x
    j_dot_cx += shift_x
    blocks = [
        (x0, y0, t_bar_w, t_bar_h),
        (t_stem_x, t_stem_y, s, t_stem_h),
        (j_x, j_stem_y, j_stem_w, j_stem_h),
        (hook_x, hook_y, hook_w, hook_h),
    ]
    def rect_to_path(x, y, w, bh):
        return f"M{_p(x)},{_p(y)}L{_p(x+w)},{_p(y)}L{_p(x+w)},{_p(y+bh)}L{_p(x)},{_p(y+bh)}z"
    if fill == FILL_NOTIFY:
        paths = [rect_to_path(*b) for b in blocks]
        return "".join(paths), "", "", ""
    top_paths = []
    for x, y, w, bh in blocks:
        top_paths.append(rect_to_path(x, y, w, bh))
    circle_path = (f"M{_p(j_dot_cx)},{_p(j_dot_cy - j_dot_r)}"
                   f"A{_p(j_dot_r)},{_p(j_dot_r)} 0 1 1 {_p(j_dot_cx)},{_p(j_dot_cy + j_dot_r)}"
                   f"A{_p(j_dot_r)},{_p(j_dot_r)} 0 1 1 {_p(j_dot_cx)},{_p(j_dot_cy - j_dot_r)}z")
    top_paths.append(circle_path)
    # 三角形（调整至质心完美居中，无偏移）
    tri_h = j_dot_r * 0.95
    tri_w = tri_h * 0.9
    tri_path = (f"M{_p(j_dot_cx - tri_w/3)},{_p(j_dot_cy - tri_h/2)}"
                f"L{_p(j_dot_cx - tri_w/3)},{_p(j_dot_cy + tri_h/2)}"
                f"L{_p(j_dot_cx + 2*tri_w/3)},{_p(j_dot_cy)}z")
    return "".join(top_paths), "", "", tri_path
def vector_wordmark(fill, color="#FFFFFF", size_dp=108):
    """生成字标的 VectorDrawable。由于 Android 矢量图限制，仅输出基础形状。"""
    top, _, _, tri = wordmark_paths(fill)
    if fill == FILL_NOTIFY:
        return f"""<?xml version="1.0" encoding="utf-8"?>
<!-- 由 custom/gen_app_icon.py 生成，请勿手工编辑 -->
<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="{size_dp}dp"
    android:height="{size_dp}dp"
    android:viewportWidth="{VIEWPORT}"
    android:viewportHeight="{VIEWPORT}">
    <path
        android:fillColor="#FFFFFF"
        android:pathData="{top}" />
</vector>
"""
    return f"""<?xml version="1.0" encoding="utf-8"?>
<!-- 由 custom/gen_app_icon.py 生成，请勿手工编辑 -->
<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="{size_dp}dp"
    android:height="{size_dp}dp"
    android:viewportWidth="{VIEWPORT}"
    android:viewportHeight="{VIEWPORT}">
    <path
        android:fillColor="#FFFFFF"
        android:pathData="{top}" />
    <!-- 紫色播放三角（向右） -->
    <path
        android:fillColor="{GRAD_A_HEX}"
        android:pathData="{tri}" />
</vector>
"""
def vector_background():
    """自适应图标背景：流光溢彩的对角渐变。"""
    lo = VIEWPORT * GRAD_INSET_ADAPTIVE
    hi = VIEWPORT - lo
    return f"""<?xml version="1.0" encoding="utf-8"?>
<!-- 由 custom/gen_app_icon.py 生成，请勿手工编辑 -->
<vector xmlns:android="http://schemas.android.com/apk/res/android"
    android:width="108dp"
    android:height="108dp"
    android:viewportWidth="{VIEWPORT}"
    android:viewportHeight="{VIEWPORT}">
    <path android:pathData="M0,0h{VIEWPORT}v{VIEWPORT}h-{VIEWPORT}z">
        <aapt:attr xmlns:aapt="http://schemas.android.com/aapt"
            name="android:fillColor">
            <gradient
                android:startX="{_p(lo)}"
                android:startY="{_p(lo)}"
                android:endX="{_p(hi)}"
                android:endY="{_p(hi)}"
                android:type="linear"
                android:tileMode="clamp">
                <item android:offset="0" android:color="{GRAD_A_HEX}" />
                <item android:offset="0.33" android:color="#5CBFE0" />
                <item android:offset="0.66" android:color="#F09EE0" />
                <item android:offset="1" android:color="{GRAD_B_HEX}" />
            </gradient>
        </aapt:attr>
    </path>
</vector>
"""
ADAPTIVE_XML = """<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@drawable/ic_launcher_background" />
    <foreground android:drawable="@drawable/ic_launcher_foreground" />
    <monochrome android:drawable="@drawable/ic_launcher_monochrome" />
</adaptive-icon>
"""
BANNER_XML = """<?xml version="1.0" encoding="utf-8"?>
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@drawable/ic_launcher_background" />
    <foreground android:drawable="@drawable/ic_banner_foreground" />
</adaptive-icon>
"""
# --- 输出清单 ---
DENSITIES = [("mdpi", 48), ("hdpi", 72), ("xhdpi", 96),
             ("xxhdpi", 144), ("xxxhdpi", 192)]
NOTIFY_DENSITIES = [("mdpi", 24), ("hdpi", 36), ("xhdpi", 48), ("xxhdpi", 72)]
LOGO_PX = 600
FAVICON_SIZES = [16, 32, 48]
MAIN_RES = "app/src/main/res"
def save_img(img, rel, **kw):
    path = os.path.join(REPO, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    for attempt in range(8):
        try:
            img.save(path, **kw)
            break
        except OSError:
            if attempt == 7:
                raise
            time.sleep(0.25)
    print(f"  {rel:62s} {img.size[0]}x{img.size[1]}")
def save_text(text, rel):
    path = os.path.join(REPO, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"  {rel}")
def render_adaptive_preview(size, shape="circle", radius_ratio=0.30):
    """按设备真实方式合成自适应图标预览（API26+），确保预览即设备所得：
      背景 = ic_launcher_background 等价的对角渐变铺满（make_gradient, inset=GRAD_INSET_ADAPTIVE）；
      前景 = ic_launcher_foreground.png（render_cat_foreground, head_k=1.0）；
      最后套 shape 蒙版仅用于预览展示各 launcher 的裁切形状（圆形/圆角）。
    与旧的"render() 直接合成"不同，这里前景/背景与实际自适应资源一一对应。"""
    bg = make_gradient(size, GRAD_INSET_ADAPTIVE)   # 等价 vector_background()
    fg = render_cat_foreground(size)    # 实际前景 PNG（放大+居中）
    bg.alpha_composite(fg)
    bg.putalpha(_mask(size, shape, radius_ratio))
    return bg


def do_preview(style="3d"):
    out = "build/icon-preview"
    print(f"[preview] -> {out}/ (Style: {style})")
    save_img(render(512, "rounded", style=style, lift_frac=LAUNCHER_LIFT_ROUNDED), f"{out}/rounded_512.png")
    save_img(render(512, "circle", fill=FILL_CIRCLE, style=style, lift_frac=LAUNCHER_LIFT_CIRCLE), f"{out}/circle_512.png")
    save_img(render(512, "square", style=style, head_k=1.0), f"{out}/square_512.png")
    save_img(render(48, "rounded", style=style, lift_frac=LAUNCHER_LIFT_ROUNDED), f"{out}/rounded_48.png")
    save_img(render(72, "rounded", style=style, lift_frac=LAUNCHER_LIFT_ROUNDED), f"{out}/rounded_72.png")
    save_img(render(96, "rounded", style=style, lift_frac=LAUNCHER_LIFT_ROUNDED), f"{out}/rounded_96.png")
    save_img(render_banner(320, 180, style), f"{out}/banner.png")
    save_img(render_adaptive_preview(432, "circle"), f"{out}/adaptive_circle.png")
    save_img(render_adaptive_preview(432, "rounded", 0.30),
              f"{out}/adaptive_squircle.png")
    mono = Image.new("RGBA", (432, 432), (0x1F, 0x1F, 0x1F, 255))
    if style == "cat":
        mono.alpha_composite(draw_cat_silhouette(432))
    else:
        mono.alpha_composite(draw_wordmark(432, FILL_SAFE, style="3d"))
    save_img(mono, f"{out}/monochrome.png")
    save_img(render(LOGO_PX, "circle", fill=FILL_CIRCLE, style=style, head_k=1.0), f"{out}/logo.png")
    for px in FAVICON_SIZES:
        save_img(render(px, "circle", fill=FILL_CIRCLE, style=style, head_k=1.0).resize(
            (px * 8, px * 8), Image.NEAREST), f"{out}/favicon_{px}.png")
    for px in (24, 36, 48, 72):
        bar = Image.new("RGBA", (px, px), (0x20, 0x21, 0x24, 255))
        bar.alpha_composite(render_notification(px, style=style))
        save_img(bar.resize((px * 8, px * 8), Image.NEAREST),
                  f"{out}/notification_{px}.png")


def do_export(style="cat"):
    """导出全部图标到 build/icon-export/，按 flavor 分文件夹（手机版/电视版）。

    目录结构镜像仓库实际资源布局，同名图标分别放入 mobile/ 与 tv/ 两个独立文件夹：
      build/icon-export/
        mobile/  手机版（launcher 圆角/圆形 + 自适应前景 + 通知 + logo + favicon）
        tv/      电视版（launcher 同上 + TV Banner + 通知 + logo）
        README.txt
    所有图标均由 render()/render_banner()/render_cat_foreground() 现生成，
    与 do_write 写入仓库、CI 打包用的图标完全一致。

    设计区分：仅手机版 launcher（圆角/圆形）使用 head_k=1.12 头部放大；
              其他所有类型（TV Banner、自适应前景、logo、favicon、playstore）
              使用 head_k=1.0 原版不放大猫头。
    """
    root = "build/icon-export"
    mob = os.path.join(root, "mobile")
    tv = os.path.join(root, "tv")
    for d in (mob, tv):
        os.makedirs(d, exist_ok=True)
    print(f"[export] -> {root}/ (Style: {style})")

    # launcher 圆角尺寸映射（ic_launcher.png 用）
    launcher_px = {"mdpi": 128, "hdpi": 192, "xhdpi": 256,
                   "xxhdpi": 384, "xxxhdpi": 512}

    def write_launcher(base_dir):
        """写入一套完整 launcher 图标（圆角 png + 圆形 webp + 自适应 XML）。"""
        for name, base in DENSITIES:
            px = launcher_px[name]
            mdir = os.path.join(base_dir, f"mipmap-{name}")
            os.makedirs(mdir, exist_ok=True)
            save_img(render(px, "rounded", style=style, lift_frac=LAUNCHER_LIFT_ROUNDED),
                     os.path.join(mdir, "ic_launcher.png"), format="PNG")
            save_img(render(base, "circle", fill=FILL_CIRCLE, style=style, lift_frac=LAUNCHER_LIFT_CIRCLE),
                     os.path.join(mdir, "ic_launcher_round.webp"),
                     format="WEBP", lossless=True, quality=100)
        # 自适应图标 XML（mipmap-anydpi-v26）
        adir = os.path.join(base_dir, "mipmap-anydpi-v26")
        os.makedirs(adir, exist_ok=True)
        save_text(ADAPTIVE_XML, os.path.join(adir, "ic_launcher.xml"))
        save_text(ADAPTIVE_XML, os.path.join(adir, "ic_launcher_round.xml"))

    def write_common(base_dir, with_banner=False):
        """写入自适应背景/前景、monochrome、通知、logo、favicon、playstore。"""
        # drawable：背景矢量 + monochrome
        dd = os.path.join(base_dir, "drawable")
        os.makedirs(dd, exist_ok=True)
        save_text(vector_background(), os.path.join(dd, "ic_launcher_background.xml"))
        if style == "cat":
            save_text(vector_cat(), os.path.join(dd, "ic_launcher_monochrome.xml"))
        else:
            save_text(vector_wordmark(FILL_SAFE),
                      os.path.join(dd, "ic_launcher_monochrome.xml"))
        # drawable-nodpi：自适应前景 PNG + app 内 logo
        dnd = os.path.join(base_dir, "drawable-nodpi")
        os.makedirs(dnd, exist_ok=True)
        # 自适应前景使用原版不放大猫头（head_k=1.0），与手机版 launcher 区分
        save_img(render_cat_foreground(432),
                 os.path.join(dnd, "ic_launcher_foreground.png"), format="PNG")
        save_img(render(LOGO_PX, "circle", fill=FILL_CIRCLE, style=style, head_k=1.0),
                 os.path.join(dnd, "ic_logo.png"), format="PNG")
        # 通知栏图标（各密度）
        for dname, px in NOTIFY_DENSITIES:
            dn = os.path.join(base_dir, f"drawable-{dname}")
            os.makedirs(dn, exist_ok=True)
            save_img(render_notification(px, style=style),
                     os.path.join(dn, "ic_notification.png"), format="PNG")
        # Play Store 512 方形（原版不放大猫头）
        save_img(render(512, "square", style=style, head_k=1.0),
                 os.path.join(base_dir, "ic_launcher-playstore.png"), format="PNG")
        # favicon.ico（原版不放大猫头）
        frames = [render(px, "circle", fill=FILL_CIRCLE, style=style, head_k=1.0)
                  for px in FAVICON_SIZES]
        save_img(frames[-1], os.path.join(base_dir, "favicon.ico"), format="ICO",
                 sizes=[(px, px) for px in FAVICON_SIZES], append_images=frames[:-1])

    # ===== 手机版 =====
    print("  [mobile] 生成手机版图标 ...")
    write_launcher(mob)
    write_common(mob)

    # ===== 电视版 =====
    print("  [tv] 生成电视版图标 ...")
    write_launcher(tv)
    write_common(tv)
    # TV 专属 Banner（head_k=1.0 原版不放大）
    bdd = os.path.join(tv, "drawable")
    os.makedirs(bdd, exist_ok=True)
    save_img(render_banner(320, 180, style),
             os.path.join(bdd, "ic_banner.png"), format="PNG")
    bnd = os.path.join(tv, "drawable-nodpi")
    os.makedirs(bnd, exist_ok=True)
    # TV banner 前景使用 head_k=1.0 原版不放大；Banner 为横版，前景不做上移（lift=0）
    save_img(render_cat_foreground(432, head_k=1.0, lift_frac=0.0, safe_ratio=1.0 / 3.0),
             os.path.join(bnd, "ic_banner_foreground.png"), format="PNG")
    badir = os.path.join(tv, "mipmap-anydpi-v26")
    os.makedirs(badir, exist_ok=True)
    save_text(BANNER_XML, os.path.join(badir, "ic_banner.xml"))

    # ===== README =====
    readme = (
        "图标导出目录（由 local_customize.py do_export 生成）\n"
        "=" * 60 + "\n\n"
        "设计区分：\n"
        "  仅手机版 launcher（圆角/圆形）：头部 k=1.12 放大（原版耳朵 + 项圈固定）\n"
        "  其他所有类型（TV Banner、自适应前景、logo、favicon、playstore）：头部原版不放大（head_k=1.0）\n"
        "  通知栏剪影 + monochrome 矢量：原版不放大猫头\n\n"
        "mobile/   手机版图标\n"
        "  mipmap-mdpi~xxxhdpi/ic_launcher.png        圆角启动器（128~512px）\n"
        "  mipmap-mdpi~xxxhdpi/ic_launcher_round.webp  圆形启动器（48~192px）\n"
        "  mipmap-anydpi-v26/ic_launcher*.xml          自适应图标配置（API26+）\n"
        "  drawable/ic_launcher_background.xml         自适应背景矢量\n"
        "  drawable/ic_launcher_monochrome.xml         主题图标单色矢量（Android13）\n"
        "  drawable-nodpi/ic_launcher_foreground.png   自适应前景彩色猫（432px，k=1.12）\n"
        "  drawable-nodpi/ic_logo.png                  App 内 Logo（600px）\n"
        "  drawable-mdpi~xxhdpi/ic_notification.png    通知栏图标（24~72px）\n"
        "  ic_launcher-playstore.png                   Play Store 商店图（512方形）\n"
        "  favicon.ico                                 网页图标\n\n"
        "tv/       电视版图标（launcher 同手机版，另含）\n"
        "  drawable/ic_banner.png                      Android TV Banner（320x180，不放大）\n"
        "  drawable-nodpi/ic_banner_foreground.png     Banner 前景（432px，不放大）\n"
        "  mipmap-anydpi-v26/ic_banner.xml             Banner 自适应配置\n\n"
        "所有图标 SS=5 超采样 + LANCZOS 降采样，高清不变形。\n"
    )
    save_text(readme, os.path.join(root, "README.txt"))
    print(f"  README.txt")
    print("[export] 完成。")


def do_write(style="3d"):
    print(f"[writing resources] (Style: {style})")
    if style == "cat":
        # cat 风格改用 PNG 前景，先彻底清理旧版白色剪影 XML（杜绝空白猫）
        _purge_residual_foreground()
    # 清空所有 flavor 的旧版启动器图标（png/webp/xml 任意格式残留），再重新生成最新版，
    # 确保打包进 APK 的图标全部是脚本最新输出，无旧版本残留
    _purge_all_launcher_icons()
    print("[vector drawables]")
    save_text(vector_background(), f"{MAIN_RES}/drawable/ic_launcher_background.xml")
    if style == "cat":
        # 自适应图标前景用完整彩色猫 PNG（透明底），而非白色矢量剪影
        # 自适应前景使用原版不放大猫头（head_k=1.0），与手机版 launcher 区分
        _remove_if_exists(f"{MAIN_RES}/drawable/ic_launcher_foreground.xml")
        save_img(render_cat_foreground(432),
                 f"{MAIN_RES}/drawable-nodpi/ic_launcher_foreground.png", format="PNG")
        # monochrome 保持纯白矢量（Android 13 主题图标系统要求），原版不放大猫头
        save_text(vector_cat(), f"{MAIN_RES}/drawable/ic_launcher_monochrome.xml")
    else:
        _remove_if_exists(f"{MAIN_RES}/drawable-nodpi/ic_launcher_foreground.png")
        save_text(vector_wordmark(FILL_SAFE), f"{MAIN_RES}/drawable/ic_launcher_foreground.xml")
        save_text(vector_wordmark(FILL_SAFE),
                  f"{MAIN_RES}/drawable/ic_launcher_monochrome.xml")
    save_text(ADAPTIVE_XML, f"{MAIN_RES}/mipmap-anydpi-v26/ic_launcher.xml")
    save_text(ADAPTIVE_XML, f"{MAIN_RES}/mipmap-anydpi-v26/ic_launcher_round.xml")
    print("[legacy launcher bitmaps]")
    for name, base in DENSITIES:
        px = {"mdpi": 128, "hdpi": 192, "xhdpi": 256,
              "xxhdpi": 384, "xxxhdpi": 512}[name]
        save_img(render(px, "rounded", style=style, lift_frac=LAUNCHER_LIFT_ROUNDED), f"{MAIN_RES}/mipmap-{name}/ic_launcher.png",
                  format="PNG")
        save_img(render(base, "circle", fill=FILL_CIRCLE, style=style, lift_frac=LAUNCHER_LIFT_CIRCLE),
                 f"{MAIN_RES}/mipmap-{name}/ic_launcher_round.webp",
                 format="WEBP", lossless=True, quality=100)
    print("[play store]")
    save_img(render(512, "square", style=style, head_k=1.0), "app/src/main/ic_launcher-playstore.png",
              format="PNG")
    print("[tv banner]")
    if style == "cat":
        _remove_if_exists("app/src/leanback/res/drawable/ic_banner_foreground.xml")
        # TV banner 前景使用 head_k=1.0 原版不放大；横版 Banner 前景不上移（lift=0）
        save_img(render_cat_foreground(432, head_k=1.0, lift_frac=0.0, safe_ratio=1.0 / 3.0),
                 "app/src/leanback/res/drawable-nodpi/ic_banner_foreground.png", format="PNG")
    else:
        _remove_if_exists("app/src/leanback/res/drawable-nodpi/ic_banner_foreground.png")
        save_text(vector_wordmark(FILL_SAFE),
                  "app/src/leanback/res/drawable/ic_banner_foreground.xml")
    save_text(BANNER_XML, "app/src/leanback/res/mipmap-anydpi-v26/ic_banner.xml")
    # TV Banner 使用 head_k=1.0 原版不放大猫头
    save_img(render_banner(320, 180, style), "app/src/leanback/res/drawable/ic_banner.png",
              format="PNG")
    print("[in-app logo]")
    save_img(render(LOGO_PX, "circle", fill=FILL_CIRCLE, style=style, head_k=1.0),
              f"{MAIN_RES}/drawable-nodpi/ic_logo.png", format="PNG")
    print("[notification]")
    if style == "cat":
        save_text(vector_cat(size_dp=24),
                  f"{MAIN_RES}/drawable-anydpi/ic_notification.xml")
    else:
        save_text(vector_wordmark(FILL_NOTIFY, size_dp=24),
                  f"{MAIN_RES}/drawable-anydpi/ic_notification.xml")
    for name, px in NOTIFY_DENSITIES:
        save_img(render_notification(px, style=style),
                 f"{MAIN_RES}/drawable-{name}/ic_notification.png", format="PNG")
    print("[web favicon]")
    sizes = sorted(FAVICON_SIZES)
    frames = [render(px, "circle", fill=FILL_CIRCLE, style=style, head_k=1.0) for px in sizes]
    save_img(frames[-1], "app/src/main/assets/favicon.ico", format="ICO",
              sizes=[(px, px) for px in sizes],
              append_images=frames[:-1])
    # ===== 强制一致性校验：实际写入图标必须与渲染/预览来源完全一致，否则判定失败 =====
    print("[verify] 校验实际产物与预览一致性 ...")
    _icons_ok, _ = verify_icons(style, verbose=True)
    if not _icons_ok:
        raise RuntimeError("图标一致性校验失败：实际写入图标与预览来源不一致（详见上方 FAIL 项）")
    print("\nDone.")


# ===== 图标一致性强制校验 =====
# 实测依据：PNG 完全无损（往返 0 差异）；WEBP lossless 的 alpha 通道、以及"合成到不透明
# 背景后的视觉"完全无损（仅完全透明像素的隐藏 RGB 被容器置零，用户不可见，故 WEBP 用视觉比对）。
VERIFY_MAX_PIXEL_DIFF = 2          # 单通道最大允许差异（容器/重采样容差）
VERIFY_MAX_MEAN_DIFF = 0.5         # 平均通道差异上限
VERIFY_MAX_DIFF_PIXEL_RATIO = 0.01  # 有差异像素占比上限（1%）


def _verify_bg(size, kind):
    """合成视觉比对用的标准不透明背景（与 render 背景一致）。"""
    inset = {"circle": GRAD_INSET_CIRCLE, "rounded": GRAD_INSET_ROUNDED}.get(kind, GRAD_INSET_SQUARE)
    return make_gradient(size, inset)


def _pixel_metrics(expected, actual, mode, bg):
    """返回 (size_ok, 最大通道差, 平均通道差, 差异像素占比)。
    mode: rgba=原始RGBA逐通道(PNG)；visual=合成到bg后比RGB(WEBP)；alpha=仅比alpha。"""
    size_ok = expected.size == actual.size
    e = expected.convert("RGBA"); a = actual.convert("RGBA")
    if mode == "visual":
        e = Image.alpha_composite(bg, e).convert("RGB")
        a = Image.alpha_composite(bg, a).convert("RGB")
    elif mode == "alpha":
        e = e.split()[3]; a = a.split()[3]
    ea = np.asarray(e).astype(int); aa = np.asarray(a).astype(int)
    d = np.abs(ea - aa)
    maxd = int(d.max()); meand = float(d.mean())
    ratio = float((d.sum(2) > 0).mean()) if d.ndim == 3 else float((d > 0).mean())
    return size_ok, maxd, meand, ratio


def verify_icons(style="cat", verbose=True):
    """强制校验 do_write 实际写入的全部图标 == 渲染函数当前输出（即 do_preview 预览来源）。

    位图逐文件"同参数重渲染 expected → 解码磁盘文件 → 像素比对"；XML 逐字符比对。
    任一项超阈值即判定失败，返回 (ok, rows)。do_write 末尾会调用本函数，失败即抛错，
    从机制上保证：脚本执行后写入的图标与预览图必然一致，否则阻断提交/CI 打包。"""
    launcher_px_map = {"mdpi": 128, "hdpi": 192, "xhdpi": 256, "xxhdpi": 384, "xxxhdpi": 512}
    rows = []

    def check_bitmap(rel, expected, mode, bg):
        disk = os.path.join(REPO, rel)
        if not os.path.exists(disk):
            rows.append((rel, False, "文件不存在")); return
        actual = Image.open(disk)
        size_ok, maxd, meand, ratio = _pixel_metrics(expected, actual, mode, bg)
        ok = size_ok and maxd <= VERIFY_MAX_PIXEL_DIFF and meand <= VERIFY_MAX_MEAN_DIFF \
            and ratio <= VERIFY_MAX_DIFF_PIXEL_RATIO
        rows.append((rel, ok, f"尺寸{'OK' if size_ok else '不符'} 最大差{maxd} "
                              f"平均{meand:.3f} 差异像素{ratio * 100:.2f}%"))

    def check_text(rel, expected_text):
        disk = os.path.join(REPO, rel)
        if not os.path.exists(disk):
            rows.append((rel, False, "文件不存在")); return
        with open(disk, "r", encoding="utf-8") as f:
            actual_text = f.read()
        rows.append((rel, actual_text == expected_text,
                     "内容一致" if actual_text == expected_text else "内容被修改/漂移"))

    # launcher 圆角 PNG + 圆形 WEBP（5 密度）
    for dname, base in DENSITIES:
        px = launcher_px_map[dname]
        check_bitmap(f"{MAIN_RES}/mipmap-{dname}/ic_launcher.png",
                     render(px, "rounded", style=style, lift_frac=LAUNCHER_LIFT_ROUNDED), "rgba", None)
        check_bitmap(f"{MAIN_RES}/mipmap-{dname}/ic_launcher_round.webp",
                     render(base, "circle", fill=FILL_CIRCLE, style=style, lift_frac=LAUNCHER_LIFT_CIRCLE),
                     "visual", _verify_bg(base, "circle"))
    # 自适应 / banner 前景 PNG
    check_bitmap(f"{MAIN_RES}/drawable-nodpi/ic_launcher_foreground.png",
                 render_cat_foreground(432), "rgba", None)
    check_bitmap("app/src/leanback/res/drawable-nodpi/ic_banner_foreground.png",
                 render_cat_foreground(432, head_k=1.0, lift_frac=0.0, safe_ratio=1.0 / 3.0), "rgba", None)
    # TV banner、in-app logo、playstore
    check_bitmap("app/src/leanback/res/drawable/ic_banner.png", render_banner(320, 180, style), "rgba", None)
    check_bitmap(f"{MAIN_RES}/drawable-nodpi/ic_logo.png",
                 render(LOGO_PX, "circle", fill=FILL_CIRCLE, style=style, head_k=1.0), "rgba", None)
    check_bitmap("app/src/main/ic_launcher-playstore.png",
                 render(512, "square", style=style, head_k=1.0), "rgba", None)
    # 通知 PNG（4 密度）
    for dname, npx in NOTIFY_DENSITIES:
        check_bitmap(f"{MAIN_RES}/drawable-{dname}/ic_notification.png",
                     render_notification(npx, style=style), "rgba", None)
    # favicon.ico：校验帧尺寸集合 + 默认(最大)主帧视觉。ICO 多帧 seek 解码不稳定，
    # favicon 又由同一 render 生成，主帧视觉正确 + 尺寸集合正确即足以保证一致。
    fav_rel = "app/src/main/assets/favicon.ico"
    fav_disk = os.path.join(REPO, fav_rel)
    if os.path.exists(fav_disk):
        ico = Image.open(fav_disk)
        got_sizes = set(ico.ico.sizes())
        expect_sizes = {(p, p) for p in FAVICON_SIZES}
        rows.append((f"{fav_rel}/sizes", got_sizes == expect_sizes,
                     f"帧尺寸 {sorted(s[0] for s in got_sizes)}" if got_sizes == expect_sizes
                     else f"帧尺寸集合{got_sizes} != {expect_sizes}"))
        ico.seek(0)
        main_fw = ico.size[0]
        exp = render(main_fw, "circle", fill=FILL_CIRCLE, style=style, head_k=1.0)
        size_ok, maxd, meand, ratio = _pixel_metrics(exp, ico.copy().convert("RGBA"),
                                                     "visual", _verify_bg(main_fw, "circle"))
        ok = size_ok and maxd <= VERIFY_MAX_PIXEL_DIFF and meand <= VERIFY_MAX_MEAN_DIFF \
            and ratio <= VERIFY_MAX_DIFF_PIXEL_RATIO
        rows.append((f"{fav_rel}/{main_fw}px", ok,
                     f"最大差{maxd} 平均{meand:.3f} 差异像素{ratio * 100:.2f}%"))
    else:
        rows.append((fav_rel, False, "文件不存在"))
    # XML（cat 风格）逐字符校验
    check_text(f"{MAIN_RES}/drawable/ic_launcher_background.xml", vector_background())
    check_text(f"{MAIN_RES}/drawable/ic_launcher_monochrome.xml", vector_cat())
    check_text(f"{MAIN_RES}/mipmap-anydpi-v26/ic_launcher.xml", ADAPTIVE_XML)
    check_text(f"{MAIN_RES}/mipmap-anydpi-v26/ic_launcher_round.xml", ADAPTIVE_XML)
    check_text("app/src/leanback/res/mipmap-anydpi-v26/ic_banner.xml", BANNER_XML)
    check_text(f"{MAIN_RES}/drawable-anydpi/ic_notification.xml", vector_cat(size_dp=24))

    ok_all = all(r[1] for r in rows)
    if verbose:
        print("=" * 72)
        print(f"[verify] 实际产物 vs 预览/渲染来源，共 {len(rows)} 项")
        for rel, ok, detail in rows:
            print(f"  [{'PASS' if ok else 'FAIL'}] {rel}  {detail}")
        print("=" * 72)
        if ok_all:
            print("  [verify] 全部一致：执行后图标与预览完全相符。")
        else:
            n = sum(1 for r in rows if not r[1])
            print(f"  [verify] {n} 项不一致：实际图标与预览不符，已阻断（禁止提交/打包）。")
    return ok_all, rows


_ANDROID_NS = "{http://schemas.android.com/apk/res/android}"


def load_config_env():
    """如果存在 custom/config.env，则用它的值覆盖 CONFIG。"""
    env_path = os.path.join(CUSTOM_DIR, "config.env")
    if not os.path.exists(env_path):
        return
    print(f"[INFO] 发现 custom/config.env，优先使用其中的配置")
    with open(env_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                line = re.sub(r"^export\s+", "", line)
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key in CONFIG:
                    CONFIG[key] = value
                    print(f"[INFO] config.env: {key} = {value}")


def validate_core_config(config):
    """在改动文件前快速失败，避免非法包名/仓库地址污染多个源码文件。"""
    errors = []
    package = str(config.get("PACKAGE_NAME", "")).strip()
    if package and not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+", package):
        errors.append(f"PACKAGE_NAME 不是合法 Android applicationId: {package!r}")

    github_repo = str(config.get("UPDATE_GITHUB_REPO", "")).strip()
    if github_repo and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", github_repo):
        errors.append(f"UPDATE_GITHUB_REPO 应为 owner/repo: {github_repo!r}")

    cnb_slug = str(config.get("CNB_REPO_SLUG", "")).strip()
    if cnb_slug and not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", cnb_slug):
        errors.append(f"CNB_REPO_SLUG 应为 group/repo: {cnb_slug!r}")

    for key in ("AUTHOR_GITHUB", "AUTHOR_CNB"):
        value = str(config.get(key, "")).strip()
        if value and not re.match(r"^https?://", value):
            errors.append(f"{key} 必须是 http(s) URL: {value!r}")

    if errors:
        for error in errors:
            print(f"[FATAL] 配置校验失败：{error}")
            _fail(error)
        return False
    print("[OK] 核心配置格式校验通过（applicationId / GitHub / CNB / 作者链接）")
    return True


# ---------------------------------------------------------------- 1. build.gradle
def modify_build_gradle(config):
    """
    修改 app/build.gradle：
      - 仅替换 applicationId（namespace 不碰！）
      - versionName 加后缀（可选）
      - 自动补全 buildFeatures { viewBinding true }
    """
    package_name = config.get("PACKAGE_NAME", "")
    version_suffix = config.get("VERSION_NAME_SUFFIX", "")
    changed_any = False

    candidates = [
        os.path.join(REPO_ROOT, "app", "build.gradle"),
        os.path.join(REPO_ROOT, "app", "build.gradle.kts"),
    ]
    for path in candidates:
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
        original = content
        filename = os.path.basename(path)

        if package_name:
            # groovy 格式 applicationId "xxx"
            content = re.sub(
                r'(applicationId\s+["\'])[^"\']+(["\'])',
                rf"\g<1>{package_name}\g<2>",
                content,
            )
            # kts 格式 applicationId = "xxx"
            content = re.sub(
                r'(applicationId\s*=\s*["\'])[^"\']+(["\'])',
                rf"\g<1>{package_name}\g<2>",
                content,
            )

        if version_suffix:
            def add_suffix(m):
                prefix, ver, quote = m.group(1), m.group(2), m.group(3)
                if not ver.endswith(version_suffix):
                    ver = ver + version_suffix
                return f"{prefix}{ver}{quote}"

            content = re.sub(
                r'(versionName\s*=?\s*["\'])([^"\']+)(["\'])',
                add_suffix,
                content,
            )

        # 自动补全 viewBinding（groovy .gradle）。
        # 上游可能写成 `viewBinding = true`，不能只匹配无等号的旧写法；
        # 判断 buildFeatures 块是否存在时也不能用 [^}]*，因为 defaultConfig 等
        # 嵌套块会让正则在到达 buildFeatures 前提前遇到 '}'。
        if filename.endswith(".gradle"):
            before_vb = content
            vb_true = re.search(r'\bviewBinding\s*(?:=\s*true|\s+true)\b', content)
            vb_false = re.search(r'\bviewBinding\s*(?:=\s*false|\s+false)\b', content)

            if vb_false and not vb_true:
                content = re.sub(
                    r'\bviewBinding\s*(?:=\s*false|\s+false)\b',
                    'viewBinding = true',
                    content,
                    count=1,
                )
            elif not vb_true:
                bf_match = re.search(r'(?m)^(?P<indent>[ \t]*)buildFeatures\s*\{', content)
                if bf_match:
                    indent = bf_match.group("indent") or "    "
                    child_indent = indent + "    "
                    replacement = (
                        bf_match.group(0)
                        + "\n"
                        + child_indent
                        + "viewBinding = true"
                    )
                    content = content[:bf_match.start()] + replacement + content[bf_match.end():]
                else:
                    android_match = re.search(r'(?m)^(?P<indent>[ \t]*)android\s*\{', content)
                    if android_match:
                        indent = android_match.group("indent") or ""
                        child_indent = indent + "    "
                        block = (
                            android_match.group(0)
                            + "\n"
                            + child_indent
                            + "buildFeatures {"
                            + "\n"
                            + child_indent
                            + "    viewBinding = true"
                            + "\n"
                            + child_indent
                            + "}"
                        )
                        content = content[:android_match.start()] + block + content[android_match.end():]

            if content != before_vb:
                changed_any = True
                print("[OK] app/build.gradle: 已启用 buildFeatures { viewBinding = true }")
            elif vb_true:
                print("[SKIP] app/build.gradle: viewBinding 已启用，无需重复注入")
            else:
                print("[WARN] app/build.gradle: 未找到 android{} 或 buildFeatures{} 块，viewBinding 补全失败，请人工检查")

        if content != original:
            # 写回前花括号平衡校验：viewBinding 插入若错位会破坏 android{} 块
            if not _brace_balance(filename, content):
                print(f"[FATAL] {filename}: 因花括号不平衡，放弃写回（保留原文件，避免 Gradle 解析失败）")
                _fail(f"{filename}: 花括号不平衡，已放弃写回")
                continue
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            changed_any = True
            print(f"[OK] app/{filename}: applicationId -> {package_name}"
                  + (f"，versionName 加后缀 {version_suffix}" if version_suffix else ""))
        else:
            print(f"[SKIP] app/{filename}: 已是目标值或无需修改")
    return changed_any


# ---------------------------------------------------------------- 2. 多语言名称
def _write_normalized_xml(tree, full_path):
    """写入 XML，并清理 ElementTree 保留注释空文本时产生的行尾空白。"""
    tree.write(full_path, encoding="utf-8", xml_declaration=True)
    with open(full_path, "rb") as f:
        raw = f.read()
    normalized = re.sub(rb"[ \t]+(?=\r?\n)", b"", raw)
    if normalized != raw:
        with open(full_path, "wb") as f:
            f.write(normalized)


def _xml_escape_text(value):
    return (
        str(value)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def modify_strings_xml(rel_path, app_name):
    """只替换 app_name 文本节点，保留注释、命名空间前缀和原始排版。"""
    full_path = os.path.join(REPO_ROOT, rel_path)
    if not os.path.exists(full_path):
        print(f"[SKIP] 文件不存在: {rel_path}")
        return False

    with open(full_path, "r", encoding="utf-8", newline="") as f:
        text = f.read()

    # 替换前确认原文件是合法 XML；替换后也再次校验，避免正则误伤资源文件。
    try:
        ET.fromstring(text.encode("utf-8"))
    except ET.ParseError as e:
        print(f"[ERROR] 解析 XML 失败 {rel_path}: {e}")
        return _fail(f"XML 解析失败 {rel_path}: {e}")

    targets = ["app_name", "app_name_tv", "app_name_short", "app_name_long"]
    target_alternation = "|".join(re.escape(name) for name in targets)
    pattern = re.compile(
        r'(?m)^(?P<head>[ \t]*<string\b(?=[^>]*\bname="(?:'
        + target_alternation
        + r')")[^>]*>)(?P<value>[^\r\n]*?)(?P<tail></string>[ \t\r]*)$'
    )
    escaped_name = _xml_escape_text(app_name)
    changed = False

    def replace_value(match):
        nonlocal changed
        head = match.group("head")
        old_value = match.group("value")
        name_match = re.search(r'\bname="([^"]+)"', head)
        field_name = name_match.group(1) if name_match else "app_name"
        if old_value != escaped_name:
            changed = True
            print(f'[OK] {rel_path}: {field_name} "{old_value}" -> "{app_name}"')
        return head + escaped_name + match.group("tail")

    new_text = pattern.sub(replace_value, text)
    if changed:
        try:
            ET.fromstring(new_text.encode("utf-8"))
        except ET.ParseError as e:
            print(f"[ERROR] 替换后的 XML 校验失败 {rel_path}: {e}")
            return _fail(f"XML 替换结果不合法 {rel_path}: {e}")
        with open(full_path, "w", encoding="utf-8", newline="") as f:
            f.write(new_text)
    return changed


def modify_all_strings(config):
    changed_any = False
    app_name = config.get("APP_NAME", "")
    zh_cn = config.get("APP_NAME_ZH_CN", app_name)
    zh_tw = config.get("APP_NAME_ZH_TW", app_name)

    files = [
        (os.path.join("app", "src", "main", "res", "values", "strings.xml"), app_name),
        (os.path.join("app", "src", "main", "res", "values-zh-rCN", "strings.xml"), zh_cn),
        (os.path.join("app", "src", "main", "res", "values-zh-rTW", "strings.xml"), zh_tw),
        (os.path.join("app", "src", "mobile", "res", "values", "strings.xml"), app_name),
        (os.path.join("app", "src", "mobile", "res", "values-zh-rCN", "strings.xml"), zh_cn),
        (os.path.join("app", "src", "mobile", "res", "values-zh-rTW", "strings.xml"), zh_tw),
        (os.path.join("app", "src", "leanback", "res", "values", "strings.xml"), app_name),
        (os.path.join("app", "src", "leanback", "res", "values-zh-rCN", "strings.xml"), zh_cn),
        (os.path.join("app", "src", "leanback", "res", "values-zh-rTW", "strings.xml"), zh_tw),
    ]
    for rel, name in files:
        if modify_strings_xml(rel, name):
            changed_any = True
    return changed_any


# ---------------------------------------------------------------- 3. 应用图标
def generate_app_icons(config):
    """程序化生成整套应用图标（整合自 custom/gen_app_icon.py 的 do_write 逻辑）。"""
    style = config.get("ICON_STYLE", "cat")
    if style not in ("cat", "3d", "iphone17"):
        print(f"[WARN] 未知风格 {style}，使用默认 cat")
        style = "cat"
    try:
        import PIL  # noqa: F401
    except Exception:
        print("[ERROR] 未安装 Pillow，无法生成图标。请先运行: pip install pillow numpy")
        return _fail("图标生成：缺少 Pillow")
    if not _ensure_numpy():
        return _fail("图标生成：numpy 不可用")
    print(f"[INFO] 正在生成图标（风格: {style}）...")
    try:
        do_write(style)
        return True
    except Exception as e:
        print(f"[ERROR] 图标生成失败: {e}")
        return False


# ---------------------------------------------------------------- 4. 启动图
def replace_startup_images(config):
    """替换开机启动图与手机端启动图。"""
    custom_dir = CUSTOM_DIR
    mappings = [
        (config.get("STARTUP_LOGO", "startup_logo.png"), [
            os.path.join("app", "src", "leanback", "res", "drawable-nodpi", "startup_logo.png"),
            os.path.join("app", "src", "main", "res", "drawable-nodpi", "startup_logo.png"),
        ]),
        (config.get("MOBILE_STARTUP", "mobile_startup.png"), [
            os.path.join("app", "src", "mobile", "res", "drawable-nodpi", "mobile_startup.png"),
        ]),
    ]
    changed_any = False
    for source_file, targets in mappings:
        source = os.path.join(custom_dir, source_file)
        if not os.path.exists(source):
            print(f"[SKIP] custom/{source_file} 不存在，跳过")
            continue
        for target_rel in targets:
            target = os.path.join(REPO_ROOT, target_rel)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            if os.path.exists(target) and os.path.getsize(target) == os.path.getsize(source):
                with open(source, "rb") as f1, open(target, "rb") as f2:
                    if f1.read() == f2.read():
                        print(f"[SKIP] {target_rel} 已是最新")
                        continue
            shutil.copy2(source, target)
            print(f"[OK] 复制 {source_file} -> {target_rel}")
            changed_any = True
    return changed_any


# ---------------------------------------------------------------- 5. AndroidManifest
def modify_android_manifest(config):
    """修改 AndroidManifest.xml 中硬编码的 android:label（如果没引用 @string）。"""
    app_name = config.get("APP_NAME", "")
    manifest_path = os.path.join(REPO_ROOT, "app", "src", "main", "AndroidManifest.xml")
    if not os.path.exists(manifest_path):
        return False
    # 必须在 parse 前注册命名空间，否则写回时 android: 前缀会变成 ns0:
    ET.register_namespace("android", "http://schemas.android.com/apk/res/android")
    ET.register_namespace("tools", "http://schemas.android.com/tools")
    try:
        tree = ET.parse(manifest_path)
        root = tree.getroot()
    except ET.ParseError as e:
        print(f"[ERROR] 解析 AndroidManifest.xml 失败: {e}")
        return _fail(f"AndroidManifest.xml 解析失败: {e}")
    changed = False
    application = root.find("application")
    if application is not None:
        label = application.get(_ANDROID_NS + "label")
        if label and not label.startswith("@") and label != app_name:
            application.set(_ANDROID_NS + "label", app_name)
            changed = True
            print(f'[OK] AndroidManifest.xml: android:label "{label}" -> "{app_name}"')
    if changed:
        _write_normalized_xml(tree, manifest_path)
    return changed


# ---------------------------------------------------------------- 5b. TV banner 接线（当贝桌面长方形）
def _patch_manifest_banner(manifest_path, banner_ref, TOOLS_NS, ANDROID_URI):
    """对单个 AndroidManifest.xml 做 banner 接线：改 banner + 加 tools:replace。"""
    if not os.path.exists(manifest_path):
        return False
    ET.register_namespace("android", ANDROID_URI)
    ET.register_namespace("tools", TOOLS_NS)
    try:
        tree = ET.parse(manifest_path)
        root = tree.getroot()
    except ET.ParseError as e:
        print(f"[ERROR] {os.path.relpath(manifest_path, REPO_ROOT)} 解析失败: {e}")
        return _fail(f"{os.path.relpath(manifest_path, REPO_ROOT)} 解析失败")

    TOOLS_REPLACE_KEY = f"{{{TOOLS_NS}}}replace"
    changed = False
    application = root.find("application")
    if application is not None:
        cur = application.get(_ANDROID_NS + "banner")
        if cur != banner_ref:
            application.set(_ANDROID_NS + "banner", banner_ref)
            changed = True
            print(f"[OK] {os.path.relpath(manifest_path, REPO_ROOT)}: android:banner {cur or '未设置'} -> {banner_ref}")
        # tools:replace 只能列出本 manifest <application> 实际赋值的属性，
        # 否则 AGP 报 "tools:replace specified ... but no new value specified"。
        # 检查哪些 android:* 属性实际存在，只把它们加入 tools:replace。
        present = []
        for attr in ("banner", "icon", "roundIcon", "label"):
            if application.get(_ANDROID_NS + attr) is not None:
                present.append(f"android:{attr}")
        if present:
            replace_attr = application.get(TOOLS_REPLACE_KEY) or ""
            have = set(x.strip() for x in replace_attr.split(","))
            miss = [x for x in present if x not in have]
            if miss:
                new_val = ",".join([x for x in (replace_attr.split(",") if replace_attr else []) if x.strip()] + miss)
                application.set(TOOLS_REPLACE_KEY, new_val)
                changed = True
                print(f"[OK] {os.path.relpath(manifest_path, REPO_ROOT)}: tools:replace = {new_val}")
    if changed:
        _write_normalized_xml(tree, manifest_path)
    return changed


def modify_manifest_banner(config):
    """强制 AndroidManifest 的 android:banner 指向 320x180 长方形 PNG drawable。

    同时处理 main 和 leanback flavor 两个 manifest（leanback flavor 自己也声明了
    @mipmap/ic_banner，不改会导致 leanback 变体合并冲突）。
    """
    banner_ref = "@drawable/ic_banner"
    TOOLS_NS = "http://schemas.android.com/tools"
    ANDROID_URI = "http://schemas.android.com/apk/res/android"

    # 需要处理的 manifest 列表：main + leanback flavor
    targets = [
        os.path.join(REPO_ROOT, "app", "src", "main", "AndroidManifest.xml"),
        os.path.join(REPO_ROOT, "app", "src", "leanback", "AndroidManifest.xml"),
    ]
    any_changed = False
    for mp in targets:
        if os.path.exists(mp):
            any_changed = _patch_manifest_banner(mp, banner_ref, TOOLS_NS, ANDROID_URI) or any_changed

    # 把 320x180 banner PNG 复制到主资源目录：
    #  - drawable-xhdpi（Android TV 官方推荐位置，320x180 对应 xhdpi）
    #  - drawable-nodpi（兜底）
    src = os.path.join(REPO_ROOT, "app", "src", "leanback", "res", "drawable", "ic_banner.png")
    copied_any = False
    if os.path.exists(src):
        for sub in ("drawable-xhdpi", "drawable-nodpi"):
            dst = os.path.join(REPO_ROOT, "app", "src", "main", "res", sub, "ic_banner.png")
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
            copied_any = True
            print(f"[OK] banner PNG -> {os.path.relpath(dst, REPO_ROOT)}（320x180）")
    else:
        print(f"[WARN] 未找到 leanback banner 源文件: {os.path.relpath(src, REPO_ROOT)}，请先跑图标生成步骤")
    # 关键校验：manifest 已把 android:banner 指向 @drawable/ic_banner，
    # 必须保证至少有一个 ic_banner.png 资源存在，否则 AAPT 合并直接报 "resource not found"。
    banner_glob = glob.glob(os.path.join(REPO_ROOT, "app", "src", "main", "res",
                                        "drawable*", "ic_banner.png"))
    if not banner_glob:
        print("[FATAL] manifest 指向 @drawable/ic_banner，但 main 资源中找不到任何 ic_banner.png！"
              " 这会导致 AAPT resource-not-found 构建失败。请先让图标生成步骤产出 banner。")
        any_changed = False
    else:
        print(f"[SANITY] @drawable/ic_banner 资源存在：{os.path.relpath(banner_glob[0], REPO_ROOT)}")
    return any_changed


# ---------------------------------------------------------------- 7. 作者链接
def modify_author_links(config):
    """修改「设置增强」页的作者链接 URL_GITHUB / URL_CNB（mobile 与 leanback 各一份）。"""
    github_url = str(config.get("AUTHOR_GITHUB", "")).strip()
    cnb_url = str(config.get("AUTHOR_CNB", "")).strip()
    changed_any = False
    candidates = [
        os.path.join(REPO_ROOT, "app", "src", "mobile", "java", "com", "fongmi",
                     "android", "tv", "ui", "fragment", "SettingEnhanceFragment.java"),
        os.path.join(REPO_ROOT, "app", "src", "leanback", "java", "com", "fongmi",
                     "android", "tv", "ui", "activity", "SettingEnhanceActivity.java"),
    ]
    for full_path in candidates:
        if not os.path.exists(full_path):
            print(f"[SKIP] 文件不存在: {os.path.relpath(full_path, REPO_ROOT)}")
            continue
        with open(full_path, "r", encoding="utf-8") as f:
            content = f.read()
        original = content
        rel_path = os.path.relpath(full_path, REPO_ROOT)
        if github_url:
            content = re.sub(
                r'(URL_GITHUB\s*=\s*")[^"]*(")',
                lambda m: m.group(1) + github_url + m.group(2),
                content,
            )
        if cnb_url:
            content = re.sub(
                r'(URL_CNB\s*=\s*")[^"]*(")',
                lambda m: m.group(1) + cnb_url + m.group(2),
                content,
            )
        if content != original:
            # 写回前健全性校验（这些是 .java 文件，防止替换逻辑破坏语法）
            _java_sanity_check(content, rel_path)
            with open(full_path, "w", encoding="utf-8") as f:
                f.write(content)
            changed_any = True
            print(f"[OK] {rel_path}: 作者链接已更新（GitHub={github_url or '未改'} / CNB={cnb_url or '未改'}）")
        else:
            print(f"[SKIP] {rel_path}: 已是目标值")
    return changed_any


# ---------------------------------------------------------------- 8. 更新链接
def modify_update_urls(config):
    """把「检查更新」的上游地址（Silent1566 / fish2035）改成你自己的仓库。

    覆盖文件：
      - 主代码：Github.java（7 个 URL 常量）、GithubProxy.java（测速探针）
      - CI 测试：GithubTest.java、GithubProxyTest.java（release-critical 必跑，不同步会挂构建）
    """
    github_repo = str(config.get("UPDATE_GITHUB_REPO", "")).strip()
    cnb_slug = str(config.get("CNB_REPO_SLUG", "")).strip()
    changed_any = False
    candidates = [
        os.path.join(REPO_ROOT, "app", "src", "main", "java", "com", "fongmi", "android", "tv", "utils", "Github.java"),
        os.path.join(REPO_ROOT, "app", "src", "main", "java", "com", "fongmi", "android", "tv", "utils", "GithubProxy.java"),
        os.path.join(REPO_ROOT, "app", "src", "test", "java", "com", "fongmi", "android", "tv", "utils", "GithubTest.java"),
        os.path.join(REPO_ROOT, "app", "src", "test", "java", "com", "fongmi", "android", "tv", "utils", "GithubProxyTest.java"),
    ]
    for full_path in candidates:
        if not os.path.exists(full_path):
            print(f"[SKIP] 文件不存在: {os.path.relpath(full_path, REPO_ROOT)}")
            continue
        with open(full_path, "r", encoding="utf-8") as f:
            content = f.read()
        original = content
        rel_path = os.path.relpath(full_path, REPO_ROOT)
        if github_repo:
            content = re.sub(r'api\.github\.com/repos/Silent1566/webhtv',
                             f'api.github.com/repos/{github_repo}', content)
            content = re.sub(r'github\.com/Silent1566/webhtv',
                             f'github.com/{github_repo}', content)
        if cnb_slug:
            content = re.sub(r'cnb\.cool/fish2035/webhtv-release',
                             f'cnb.cool/{cnb_slug}', content)
        if content != original:
            # 写回前健全性校验（这些是 .java 文件，防止替换逻辑破坏语法）
            _java_sanity_check(content, rel_path)
            with open(full_path, "w", encoding="utf-8") as f:
                f.write(content)
            changed_any = True
            print(f"[OK] {rel_path}: 更新链接已替换（GitHub={github_repo or '未改'} / CNB={cnb_slug or '未改'}）")
        else:
            print(f"[SKIP] {rel_path}: 已是目标值")
    return changed_any


# ---------------------------------------------------------------- 通用：Java 代码生成后健全性校验
def _java_sanity_check(content, label, require_patterns=None, forbid_patterns=None):
    '''
    在写回 .java 文件前调用，检查字符串拼接生成的 Java 代码是否存在明显语法问题。
    不通过则抛异常，使脚本以非零码退出，避免错误流入 Gradle 编译阶段（1~2 分钟后才报错）。
    检查项：
      1) 圆括号/花括号/方括号平衡（跳过字符串/字符字面量内的括号）
      2) 生成代码中使用的常见类型是否有对应 import（ArrayList, List, Map, HashMap 等）
      3) 含方法调用的非空行是否以 ; 或 { 或 } 结尾（排除注释和控制结构）
      4) require_patterns：每个正则必须能在代码中找到（生成代码块完整性校验）
      5) forbid_patterns：每个正则不得在代码中出现（残留/重复块校验）
    '''
    errors = []

    # 1) 括号平衡（忽略字符串字面量中的括号——简单处理：逐字符扫描，遇到 " 切换字符串状态）
    in_str = False
    in_char = False
    escape = False
    depth = {'()': 0, '{}': 0, '[]': 0}
    for ch in content:
        if escape:
            escape = False
            continue
        if ch == '\\' and (in_str or in_char):
            escape = True
            continue
        if ch == '"' and not in_char:
            in_str = not in_str
            continue
        if ch == "'" and not in_str:
            in_char = not in_char
            continue
        if in_str or in_char:
            continue
        if ch == '(':
            depth['()'] += 1
        elif ch == ')':
            depth['()'] -= 1
        elif ch == '{':
            depth['{}'] += 1
        elif ch == '}':
            depth['{}'] -= 1
        elif ch == '[':
            depth['[]'] += 1
        elif ch == ']':
            depth['[]'] -= 1
        for k, v in depth.items():
            if v < 0:
                errors.append(f"括号 {k} 出现未匹配的闭合（深度={v}）")
                depth[k] = 0  # 重置避免重复报错
    for k, v in depth.items():
        if v != 0:
            errors.append(f"括号 {k} 不平衡，剩余深度={v}")

    # 2) 常见类型 import 检查（仅当代码中确实使用了该类型时）
    _type_import_map = {
        'ArrayList': 'import java.util.ArrayList;',
        'List': 'import java.util.List;',
        'Map': 'import java.util.Map;',
        'HashMap': 'import java.util.HashMap;',
        'Set': 'import java.util.Set;',
        'HashSet': 'import java.util.HashSet;',
        'Collections': 'import java.util.Collections;',
        'Objects': 'import java.util.Objects;',
        'Optional': 'import java.util.Optional;',
    }
    # 去掉注释和字符串后再检查类型使用，避免误报
    _code_only = re.sub(r'//.*', '', content)
    _code_only = re.sub(r'/\*.*?\*/', '', _code_only, flags=re.DOTALL)
    for _type, _import in _type_import_map.items():
        # 匹配作为类型使用的情况（前面是非字母数字，后面是 < 或空格或 .）
        if re.search(r'(?<![A-Za-z0-9_])' + re.escape(_type) + r'[<\s.]', _code_only):
            if _import not in content:
                errors.append(f"使用了 {_type} 但缺少 {_import}")

    # 3) 语句结尾检查：含方法调用( 的非空行，若不是注释/控制结构/注解，应以 ; { } 结尾
    #    关键：用跨行括号深度追踪识别跨行表达式（assertEquals(\n  a,\n  b\n);）
    #    行末深度 > 0 说明在跨行方法调用/参数列表内，跳过收尾检查。
    _lines = content.split('\n')
    _line_end_depth = [0] * len(_lines)
    _d = 0
    _in_str = False
    _in_char = False
    _in_line_comment = False
    _in_block_comment = False
    _escape = False
    for _li, _raw_line in enumerate(_lines):
        _in_line_comment = False
        _i = 0
        while _i < len(_raw_line):
            _ch = _raw_line[_i]
            _nxt = _raw_line[_i + 1] if _i + 1 < len(_raw_line) else ''
            if _escape:
                _escape = False
                _i += 1
                continue
            if _in_line_comment:
                break
            if _in_block_comment:
                if _ch == '*' and _nxt == '/':
                    _in_block_comment = False
                    _i += 2
                    continue
                _i += 1
                continue
            if _ch == '\\' and (_in_str or _in_char):
                _escape = True
                _i += 1
                continue
            if _ch == '/' and _nxt == '/':
                _in_line_comment = True
                break
            if _ch == '/' and _nxt == '*':
                _in_block_comment = True
                _i += 2
                continue
            if _ch == '"' and not _in_char:
                _in_str = not _in_str
                _i += 1
                continue
            if _ch == "'" and not _in_str:
                _in_char = not _in_char
                _i += 1
                continue
            if _in_str or _in_char:
                _i += 1
                continue
            # 仅追踪圆括号 () 深度——用于识别跨行方法调用/参数列表
            # 花括号 {}（类/方法体）和方括号 [] 不参与，否则方法内所有行深度都 >0
            if _ch == '(':
                _d += 1
            elif _ch == ')':
                _d -= 1
            _i += 1
        _line_end_depth[_li] = _d

    for _lineno, _line in enumerate(_lines, 1):
        stripped = _line.strip()
        if not stripped or stripped.startswith('//') or stripped.startswith('*') or stripped.startswith('/*'):
            continue
        if stripped.startswith('@'):  # 注解
            continue
        # 控制结构行（if/for/while/else/switch/case/try/catch/finally/do/synchronized）
        if re.match(r'^(if|for|while|else|switch|case|try|catch|finally|do|synchronized)\b', stripped):
            continue
        # 类/方法/接口声明行
        if re.match(r'^(public|private|protected|static|final|abstract|class|interface|enum|void|return)\b', stripped) and stripped.endswith('{'):
            continue
        # 跨行表达式：行末括号深度 > 0，说明在跨行方法调用/参数列表内（如 assertEquals(\n  a,\n  b\n);）
        if _line_end_depth[_lineno - 1] > 0:
            continue
        # 跨行表达式/链式调用续行：以运算符或 . 开头（如 || foo()、.bar()、+ baz）
        if re.match(r'^(\|\||&&|\+|-|\*|/|%|\?|:|==|!=|<=|>=|<|>|instanceof|\.)', stripped):
            continue
        # 待续行：以运算符结尾且无分号（如 foo() ||、bar() +）
        if re.search(r'(\|\||&&|\+|-|\*|/|%|\?|:)$', stripped) and not stripped.endswith(';'):
            continue
        # return 开头但不以 ; 结尾（跨行 return 第一行，如 return foo()）
        if stripped.startswith('return ') and not stripped.endswith(';'):
            continue
        # 以 ( 结尾：跨行方法调用/构造的开始（深度追踪已覆盖，此处为双重保险）
        if stripped.endswith('('):
            continue
        # 只检查含 '(' 且不含 '{' 开头的行（可能是方法调用语句）
        if '(' in stripped and not stripped.endswith(';') and not stripped.endswith('{') and not stripped.endswith('}') and not stripped.endswith(','):
            # 排除 package/import 行
            if not stripped.startswith('package ') and not stripped.startswith('import '):
                errors.append(f"第{_lineno}行语句可能未正确结尾（期望 ; 或 {{/}}）：{stripped[:80]}")

    # 4) 必现模式校验（生成代码块完整性）
    for _pat in (require_patterns or []):
        if not re.search(_pat, content):
            errors.append(f"必须包含的模式缺失：{_pat}")

    # 5) 禁止模式校验（残留/重复块）
    for _pat in (forbid_patterns or []):
        if re.search(_pat, content):
            errors.append(f"禁止出现的模式仍存在：{_pat}")

    if errors:
        raise RuntimeError(
            f"[FATAL] Java 健全性校验未通过 ({label})：\n"
            + "\n".join(f"  - {e}" for e in errors)
            + "\n  请检查 local_customize.py 中的字符串拼接逻辑，修复后重新运行。"
        )
    print(f"[SANITY] {label}: Java 健全性校验通过（括号平衡 + import 完整 + 语句收尾 + 模式校验）")


def _yaml_looks_ok(label, content):
    """写回 workflow YAML 前做解析校验；pyyaml 不可用时降级为关键片段存在性检查。

    GitHub Actions 对 YAML 缩进极其敏感，行级手术一旦破坏缩进，
    CI 会在「开始执行」阶段直接报 "Invalid workflow file" 而不是编译错误。
    这里在本地提前挡住。
    """
    if not content:
        return False
    if _YAML_OK:
        try:
            _yaml.safe_load(content)
            print(f"[SANITY] {label}: YAML 解析通过（缩进/结构未破坏）")
            return True
        except Exception as e:
            print(f"[FATAL] {label}: YAML 改完后无法解析 —— {e}")
            print("        这会导致 GitHub Actions 直接报 Invalid workflow file，请检查行级手术逻辑。")
            return _fail(f"{label}: YAML 改完后无法解析 —— {e}")
    # 降级：必须有 on/jobs 顶层键（未装 pyyaml 时的粗检）
    if not (("on:" in content or "name:" in content) and "jobs:" in content):
        print(f"[WARN] {label}: 未发现 on:/jobs: 结构，疑似 YAML 被破坏（未装 pyyaml，仅粗检）")
        return False
    return True


def _brace_balance(label, content):
    """Groovy/KTS 花括号平衡粗检；识别注释、普通字符串和三引号字符串。

    不能把注释里的英文撇号（例如 Robolectric's）当成字符串起点，否则注释后的
    所有 ``}`` 都会被字符串状态吞掉，产生 depth=3 的误报并阻止正常写回。
    """
    depth = 0
    min_d = 0
    i = 0
    n = len(content)
    state = "code"  # code | line_comment | block_comment | string
    quote = ""
    triple = False

    while i < n:
        ch = content[i]
        nxt = content[i + 1] if i + 1 < n else ""

        if state == "line_comment":
            if ch == "\n":
                state = "code"
            i += 1
            continue

        if state == "block_comment":
            if ch == "*" and nxt == "/":
                state = "code"
                i += 2
            else:
                i += 1
            continue

        if state == "string":
            if ch == "\\" and not triple:
                i += 2
                continue
            if triple:
                if content.startswith(quote * 3, i):
                    state = "code"
                    i += 3
                else:
                    i += 1
                continue
            if ch == quote:
                state = "code"
            elif ch == "\n":
                # 合法 Groovy 普通字符串不应跨行；遇到换行恢复代码态，避免错误级联。
                state = "code"
            i += 1
            continue

        if ch == "/" and nxt == "/":
            state = "line_comment"
            i += 2
            continue
        if ch == "/" and nxt == "*":
            state = "block_comment"
            i += 2
            continue
        if ch in ('"', "'"):
            quote = ch
            triple = content.startswith(ch * 3, i)
            state = "string"
            i += 3 if triple else 1
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            min_d = min(min_d, depth)
        i += 1

    if depth != 0 or min_d < 0:
        print(f"[FATAL] {label}: 花括号不平衡（depth={depth}, min={min_d}），写回会破坏 Gradle 脚本！")
        return False
    print(f"[SANITY] {label}: 花括号平衡（depth 最终为 0）")
    return True


GRADLE_GOOGLE_MAVEN_URL = "https://dl.google.com/dl/android/maven2/"
GRADLE_CENTRAL_MIRROR_URL = "https://maven-central.storage-download.googleapis.com/maven2/"
GRADLE_REPOSITORY_FALLBACK_FLAG = "allowInsecureContinueWhenDisabled.set(true)"


def _gradle_block_end(lines, start):
    """从含 '{' 的 start 行开始，按注释/字符串感知的花括号深度找块结束行。"""
    depth = 0
    started = False
    state = "code"  # code | line_comment | block_comment | string
    quote = ""
    triple = False

    for i in range(start, len(lines)):
        line = lines[i]
        j = 0
        while j < len(line):
            ch = line[j]
            nxt = line[j + 1] if j + 1 < len(line) else ""

            if state == "line_comment":
                break
            if state == "block_comment":
                if ch == "*" and nxt == "/":
                    state = "code"
                    j += 2
                else:
                    j += 1
                continue
            if state == "string":
                if not triple and ch == "\\":
                    j += 2
                    continue
                if triple:
                    if line.startswith(quote * 3, j):
                        state = "code"
                        j += 3
                    else:
                        j += 1
                    continue
                if ch == quote:
                    state = "code"
                j += 1
                continue

            if ch == "/" and nxt == "/":
                state = "line_comment"
                break
            if ch == "/" and nxt == "*":
                state = "block_comment"
                j += 2
                continue
            if ch in ('"', "'"):
                quote = ch
                triple = line.startswith(ch * 3, j)
                state = "string"
                j += 3 if triple else 1
                continue
            if ch == "{":
                depth += 1
                started = True
            elif ch == "}":
                depth -= 1
            j += 1

        if state == "line_comment":
            state = "code"
        if started and depth == 0:
            return i
    return None


def _named_gradle_block_range(lines, name, search_from=0):
    pattern = re.compile(rf"^\s*{re.escape(name)}\s*\{{")
    for i in range(search_from, len(lines)):
        if pattern.search(lines[i]):
            end = _gradle_block_end(lines, i)
            if end is not None:
                return i, end
    return None


def _enable_gradle_repository_fallback(lines, start=0, end=None):
    """给 Maven 仓库块补 allowInsecureContinueWhenDisabled，保证 429/断连后继续尝试后续源。"""
    if end is None:
        end = len(lines) - 1
    repo_name = r"(?:gradlePluginPortal|mavenCentral|google|maven)"
    edits = []
    for i in range(start, end + 1):
        line = lines[i]
        indent = line[:len(line) - len(line.lstrip())]

        call_match = re.match(
            rf"^(\s*)(?:gradlePluginPortal|mavenCentral|google)\(\)\s*(?://.*)?$",
            line,
        )
        if call_match:
            child = indent + "    "
            replacement = [
                f"{indent}{call_match.group(0).strip().split('(')[0]} {{",
                f"{child}{GRADLE_REPOSITORY_FALLBACK_FLAG}",
                f"{indent}}}",
            ]
            edits.append((i, 1, replacement))
            continue

        if not re.match(rf"^\s*{repo_name}\b", line):
            continue
        if GRADLE_REPOSITORY_FALLBACK_FLAG in line:
            continue

        if "{" in line and "}" in line:
            new_line = line.replace("{", "{ " + GRADLE_REPOSITORY_FALLBACK_FLAG + ";", 1)
            if new_line != line:
                edits.append((i, 1, [new_line]))
            continue

        if "{" in line:
            block_end = _gradle_block_end(lines, i)
            if block_end is None or block_end > end:
                continue
            block_text = "\n".join(lines[i:block_end + 1])
            if GRADLE_REPOSITORY_FALLBACK_FLAG in block_text:
                continue
            child = indent + "    "
            edits.append((i + 1, 0, [f"{child}{GRADLE_REPOSITORY_FALLBACK_FLAG}"]))

    for index, remove_count, replacement in sorted(edits, key=lambda item: item[0], reverse=True):
        lines[index:index + remove_count] = replacement
    return len(edits)


def _insert_gradle_repository_urls(lines, parent_name, urls, after_local_maven=False):
    parent_range = _named_gradle_block_range(lines, parent_name)
    if parent_range is None:
        return 0
    parent_start, parent_end = parent_range
    repos_range = None
    for i in range(parent_start + 1, parent_end):
        if re.match(r"^\s*repositories\s*\{", lines[i]):
            repos_end = _gradle_block_end(lines, i)
            if repos_end is not None:
                repos_range = (i, repos_end)
                break
    if repos_range is None:
        return 0

    repos_start, repos_end = repos_range
    section_text = "\n".join(lines[repos_start:repos_end + 1])
    missing = [url for url in urls if url not in section_text]
    if not missing:
        return 0

    insert_at = repos_start + 1
    if after_local_maven:
        for i in range(repos_start + 1, repos_end):
            if "third_party/maven" in lines[i]:
                block_end = _gradle_block_end(lines, i)
                insert_at = (block_end if block_end is not None else i) + 1
                break

    base_indent = lines[repos_start][:len(lines[repos_start]) - len(lines[repos_start].lstrip())]
    child_indent = base_indent + "    "
    snippet = []
    for url in missing:
        snippet.extend([
            f"{child_indent}maven {{",
            f"{child_indent}    url = uri(\"{url}\")",
            f"{child_indent}    {GRADLE_REPOSITORY_FALLBACK_FLAG}",
            f"{child_indent}}}",
        ])
    lines[insert_at:insert_at] = snippet
    return len(missing)


def _harden_gradle_repository_settings(content):
    lines = content.split("\n")
    inserted = 0
    inserted += _insert_gradle_repository_urls(
        lines,
        "pluginManagement",
        [GRADLE_GOOGLE_MAVEN_URL, GRADLE_CENTRAL_MIRROR_URL],
        after_local_maven=False,
    )
    inserted += _insert_gradle_repository_urls(
        lines,
        "dependencyResolutionManagement",
        [GRADLE_GOOGLE_MAVEN_URL, GRADLE_CENTRAL_MIRROR_URL],
        after_local_maven=True,
    )
    flagged = _enable_gradle_repository_fallback(lines)
    return "\n".join(lines), inserted + flagged


def validate_gradle_repository_settings(content):
    """校验 AGP 插件源顺序、本地 Maven 优先级、仓库禁用后回退和项目仓库模式。"""
    errors = []

    def block_text(name):
        lines = content.split("\n")
        block_range = _named_gradle_block_range(lines, name)
        if block_range is None:
            return ""
        start, end = block_range
        return "\n".join(lines[start:end + 1])

    plugin = block_text("pluginManagement")
    dependency = block_text("dependencyResolutionManagement")
    if not plugin:
        errors.append("settings.gradle 缺少 pluginManagement 块")
    if not dependency:
        errors.append("settings.gradle 缺少 dependencyResolutionManagement 块")

    if plugin:
        google_pos = plugin.find(GRADLE_GOOGLE_MAVEN_URL)
        portal_pos = plugin.find("gradlePluginPortal")
        central_pos = plugin.find("mavenCentral")
        if google_pos < 0:
            errors.append("pluginManagement 未显式配置 Google Maven，AGP 插件标记可能解析失败")
        if google_pos >= 0 and portal_pos >= 0 and google_pos > portal_pos:
            errors.append("Google Maven 应位于 gradlePluginPortal 之前")
        if google_pos >= 0 and central_pos >= 0 and google_pos > central_pos:
            errors.append("Google Maven 应位于 mavenCentral 之前")
        if GRADLE_REPOSITORY_FALLBACK_FLAG not in plugin:
            errors.append("pluginManagement 仓库缺少 allowInsecureContinueWhenDisabled 回退保护")

    if dependency:
        local_pos = dependency.find("third_party/maven")
        google_pos = dependency.find(GRADLE_GOOGLE_MAVEN_URL)
        if local_pos >= 0 and google_pos >= 0 and local_pos > google_pos:
            errors.append("third_party/maven 本地仓库应保持在远程 Google Maven 之前")
        if "RepositoriesMode.FAIL_ON_PROJECT_REPOS" not in dependency:
            errors.append("dependencyResolutionManagement 必须保留 FAIL_ON_PROJECT_REPOS")
        if GRADLE_REPOSITORY_FALLBACK_FLAG not in dependency:
            errors.append("dependencyResolutionManagement 仓库缺少 allowInsecureContinueWhenDisabled 回退保护")

    return errors


def ensure_gradle_repository_resilience(config=None):
    """幂等修复 settings.gradle：Google 源前置 + 429/通信错误后继续回退其他 Maven 源。"""
    rel_path = os.path.join("settings.gradle")
    full_path = os.path.join(REPO_ROOT, rel_path)
    if not os.path.exists(full_path):
        print(f"[SKIP] {rel_path} 不存在，跳过 Gradle 仓库韧性修复")
        return _fail(f"{rel_path} 不存在，无法固化 AGP/Maven 仓库配置")

    with open(full_path, "r", encoding="utf-8") as f:
        original = f.read()
    try:
        updated, action_count = _harden_gradle_repository_settings(original)
    except Exception as e:
        print(f"[FATAL] {rel_path}: 仓库配置自动修复异常: {e}")
        return _fail(f"{rel_path}: 仓库配置自动修复异常: {e}")

    if updated != original:
        if not _brace_balance(rel_path, updated):
            return _fail(f"{rel_path}: 花括号不平衡，已放弃写回")
        with open(full_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(updated)
        print(f"[OK] {rel_path}: 已固化 Google Maven 优先与仓库失败后继续回退配置（{action_count} 处）")
        with open(full_path, "r", encoding="utf-8") as f:
            verify = f.read()
    else:
        verify = original
        print(f"[SKIP] {rel_path}: Gradle 仓库韧性配置已存在")

    errors = validate_gradle_repository_settings(verify)
    if errors:
        for error in errors:
            print(f"[ERROR] {rel_path}: {error}")
        if AUTO_ROLLBACK and updated != original:
            with open(full_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(original)
            print(f"[ROLLBACK] {rel_path}: 校验失败，已还原修改前内容")
        return _fail(f"{rel_path}: " + "；".join(errors))

    print(f"[VERIFY] {rel_path}: Gradle 插件/依赖仓库顺序与失败回退校验通过")
    return updated != original


def ensure_android_ci_cache_clean_step(content):
    """为带 Gradle cache 的 setup-java Job 幂等补充过期 modules-2 清理步骤。"""
    marker = "Clear stale Gradle module cache"
    lines = content.split("\n")
    changed = 0

    def find_step_dash_indent(index):
        """Return indentation of the YAML sequence dash owning ``index``."""
        for j in range(index, -1, -1):
            stripped = lines[j].lstrip()
            if stripped.startswith("- "):
                return " " * (len(lines[j]) - len(stripped))
        return "      "

    # Repair blocks inserted by older script versions.  The old implementation
    # derived the dash indent from ``uses:`` (8 spaces), producing an invalid
    # sequence where the inserted item was deeper than the following step.
    for i, line in enumerate(lines):
        if marker not in line or not line.lstrip().startswith("- name:"):
            continue
        dash_indent = find_step_dash_indent(i - 1)
        expected_name = f"{dash_indent}- name: {marker}"
        if line != expected_name:
            lines[i] = expected_name
            changed += 1
        if i + 1 < len(lines) and lines[i + 1].strip() == "run: |":
            expected_run = f"{dash_indent}  run: |"
            if lines[i + 1] != expected_run:
                lines[i + 1] = expected_run
                changed += 1
        if i + 2 < len(lines) and "caches/modules-2" in lines[i + 2]:
            expected_cmd = (
                f"{dash_indent}    rm -rf "
                '"${GRADLE_USER_HOME:-$HOME/.gradle}/caches/modules-2"'
            )
            if lines[i + 2] != expected_cmd:
                lines[i + 2] = expected_cmd
                changed += 1

    if marker in "\n".join(lines):
        return "\n".join(lines), changed

    insertions = []
    for i, line in enumerate(lines):
        if "uses:" not in line or "actions/setup-java@" not in line:
            continue
        uses_indent = len(line) - len(line.lstrip())
        dash_indent = find_step_dash_indent(i - 1)
        if len(dash_indent) >= uses_indent:
            dash_indent = " " * max(0, uses_indent - 2)
        step_end = len(lines) - 1
        for j in range(i + 1, len(lines)):
            stripped = lines[j].lstrip()
            current_indent = len(lines[j]) - len(stripped)
            if stripped.startswith("- ") and current_indent <= len(dash_indent):
                step_end = j - 1
                break
        block = "\n".join(lines[i:step_end + 1])
        if "cache: gradle" not in block:
            continue
        child_indent = dash_indent + "  "
        script_indent = dash_indent + "    "
        insertions.append((step_end + 1, [
            "",
            f"{dash_indent}- name: {marker}",
            f"{child_indent}run: |",
            f'{script_indent}rm -rf "${{GRADLE_USER_HOME:-$HOME/.gradle}}/caches/modules-2"',
        ]))

    for index, snippet in sorted(insertions, key=lambda item: item[0], reverse=True):
        lines[index:index] = snippet
        changed += 1
    return "\n".join(lines), changed


# CNB 单连接限速明显，使用独立下载器做 4 路 Range 分段下载。
# 模板内不含 Python 插值，写盘前/写盘后均做关键结构与括号校验。
CNB_UPDATE_TRANSFER_JAVA = r'''package com.fongmi.android.tv.update;

import com.fongmi.android.tv.App;
import com.fongmi.android.tv.utils.Task;
import com.github.catvod.utils.Path;

import java.io.BufferedInputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.RandomAccessFile;
import java.util.ArrayList;
import java.util.List;
import java.util.Set;
import java.util.concurrent.Callable;
import java.util.concurrent.CompletionService;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.ExecutorCompletionService;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.atomic.AtomicLong;

import okhttp3.Call;
import okhttp3.Request;
import okhttp3.Response;
import okhttp3.ResponseBody;

/**
 * CNB throttles a single connection much more aggressively than several Range requests.
 * Keep the original transfer for every other source and use four verified ranges only here.
 */
public final class CnbUpdateTransfer implements UpdateTransfer {

    private static final int CONNECTIONS = 4;
    private static final int BUFFER_SIZE = 16384;

    private final String url;
    private final File file;
    private final long expectedSize;
    private final Set<Call> calls = ConcurrentHashMap.newKeySet();
    private final AtomicLong downloaded = new AtomicLong();
    private final Object progressLock = new Object();

    private volatile boolean canceled;
    private volatile ExecutorService executor;
    private volatile Future<?> future;
    private volatile HttpUpdateTransfer fallback;

    private long startTime;
    private long progressTime;
    private long progressBytes;

    public CnbUpdateTransfer(String url, File file, long expectedSize) {
        this.url = UpdateUrl.requireHttpsUrl(url);
        if (!this.url.startsWith("https://cnb.cool/")) throw new IllegalArgumentException("Not a CNB URL");
        this.file = file;
        this.expectedSize = Math.max(0, expectedSize);
    }

    @Override
    public void start(Callback callback) {
        canceled = false;
        if (expectedSize <= 0) {
            startFallback(callback);
            return;
        }
        future = Task.submit(() -> download(callback));
    }

    @Override
    public void cancel() {
        canceled = true;
        if (fallback != null) fallback.cancel();
        if (future != null) future.cancel(true);
        if (executor != null) executor.shutdownNow();
        cancelCalls();
        Path.clear(file);
    }

    private void startFallback(Callback callback) {
        HttpUpdateTransfer transfer = new HttpUpdateTransfer(url, file, expectedSize);
        fallback = transfer;
        transfer.start(callback);
    }

    private void download(Callback callback) {
        try {
            // A server without Range support keeps the proven single-stream implementation.
            if (!supportsRanges()) {
                if (!canceled) startFallback(callback);
                return;
            }
            Path.clear(file);
            try (RandomAccessFile output = new RandomAccessFile(Path.create(file), "rw")) {
                output.setLength(expectedSize);
            }

            downloaded.set(0);
            startTime = System.currentTimeMillis();
            progressTime = startTime;
            progressBytes = 0;
            postProgress(callback, 0, true);

            ExecutorService pool = Executors.newFixedThreadPool(CONNECTIONS);
            executor = pool;
            CompletionService<Void> completion = new ExecutorCompletionService<>(pool);
            List<Future<Void>> tasks = new ArrayList<>();
            try {
                for (int i = 0; i < CONNECTIONS; i++) {
                    long start = expectedSize * i / CONNECTIONS;
                    long end = expectedSize * (i + 1) / CONNECTIONS - 1;
                    tasks.add(completion.submit(newRangeTask(callback, start, end)));
                }
                for (int i = 0; i < CONNECTIONS; i++) {
                    try {
                        completion.take().get();
                    } catch (InterruptedException e) {
                        Thread.currentThread().interrupt();
                        throw new IOException("Download interrupted", e);
                    } catch (ExecutionException e) {
                        Throwable cause = e.getCause();
                        if (cause instanceof Exception) throw (Exception) cause;
                        throw e;
                    }
                }
            } catch (Exception e) {
                for (Future<Void> task : tasks) task.cancel(true);
                cancelCalls();
                throw e;
            } finally {
                pool.shutdownNow();
                executor = null;
            }

            if (canceled) return;
            if (downloaded.get() != expectedSize) throw new IOException("Download size mismatch");
            postProgress(callback, downloaded.get(), true);
            App.post(() -> {
                if (!canceled) callback.success(file);
            });
        } catch (Exception e) {
            Path.clear(file);
            if (canceled) return;
            App.post(() -> callback.error(message(e)));
        } finally {
            future = null;
        }
    }

    private Callable<Void> newRangeTask(Callback callback, long start, long end) {
        return () -> {
            downloadRange(callback, start, end);
            return null;
        };
    }

    private boolean supportsRanges() throws IOException {
        Request request = request("bytes=0-0");
        Call call = UpdateHttp.client().newCall(request);
        calls.add(call);
        try (Response response = call.execute()) {
            if (response.code() == 200) return false;
            if (response.code() != 206) throw new IOException("Download failed: HTTP " + response.code());
            String expected = "bytes 0-0/" + expectedSize;
            if (!expected.equals(response.header("Content-Range"))) throw new IOException("Invalid CNB Content-Range");
            return true;
        } finally {
            calls.remove(call);
        }
    }

    private void downloadRange(Callback callback, long start, long end) throws IOException {
        long rangeSize = end - start + 1;
        Request request = request("bytes=" + start + "-" + end);
        Call call = UpdateHttp.client().newCall(request);
        calls.add(call);
        try (Response response = call.execute()) {
            if (response.code() != 206) throw new IOException("Range download failed: HTTP " + response.code());
            String expected = "bytes " + start + "-" + end + "/" + expectedSize;
            if (!expected.equals(response.header("Content-Range"))) throw new IOException("Invalid CNB range response");
            ResponseBody body = response.body();
            if (body == null) throw new IOException("Range download failed: empty response");
            if (body.contentLength() > 0 && body.contentLength() != rangeSize) throw new IOException("Range size mismatch");
            streamRange(callback, body.byteStream(), start, rangeSize);
        } finally {
            calls.remove(call);
        }
    }

    private void streamRange(Callback callback, InputStream source, long start, long rangeSize) throws IOException {
        try (BufferedInputStream input = new BufferedInputStream(source); RandomAccessFile output = new RandomAccessFile(file, "rw")) {
            output.seek(start);
            byte[] buffer = new byte[BUFFER_SIZE];
            long rangeBytes = 0;
            int count;
            while ((count = input.read(buffer)) != -1) {
                if (canceled || Thread.currentThread().isInterrupted()) throw new IOException("Canceled");
                if (rangeBytes + count > rangeSize) throw new IOException("Range exceeds expected size");
                output.write(buffer, 0, count);
                rangeBytes += count;
                postProgress(callback, downloaded.addAndGet(count), false);
            }
            if (rangeBytes != rangeSize) throw new IOException("Range download incomplete");
        }
    }

    private Request request(String range) {
        return new Request.Builder().url(url).header("Accept-Encoding", "identity").header("Range", range).build();
    }

    private void postProgress(Callback callback, long bytes, boolean force) {
        long now = System.currentTimeMillis();
        int progress;
        long speed;
        long elapsed;
        synchronized (progressLock) {
            if (!force && now - progressTime < 500) return;
            progress = (int) (bytes * 100 / expectedSize);
            speed = (bytes - progressBytes) * 1000 / Math.max(1, now - progressTime);
            elapsed = now - startTime;
            progressTime = now;
            progressBytes = bytes;
        }
        App.post(() -> {
            if (!canceled) callback.progress(progress, bytes, expectedSize, speed, elapsed);
        });
    }

    private void cancelCalls() {
        for (Call call : calls) call.cancel();
    }

    private String message(Exception e) {
        return e.getMessage() == null ? e.getClass().getSimpleName() : e.getMessage();
    }
}
'''


# ---------------------------------------------------------------- 8. 更新顺序：CNB 优先
def modify_update_order(config):
    '''
    增强更新机制（Updater.java + Github.java），对齐线上真实代码结构：
      1) getUpdate()：先读 CNB raw manifest（https://cnb.cool/<slug>/-/git/raw/main/apk/xx.json，
         由 sync-cnb-release.sh 在 sync_cnb 时推送），失败才回退 GitHub API。
      2) parseDownloads()/getApkUrl()：manifest 的 apk 字段为 CNB 直链（sync-cnb-release.sh 已改写）时，
         APK 下载地址优先用 CNB Release 直链 https://cnb.cool/<slug>/-/releases/download/<tag>/xx.apk；
         缺文件名时按 CNB Release tag 构造直链，GitHub 只作为兜底下载源。
      3) getGithubApkUrl()：无论 apk 字段是否为 CNB 绝对地址，都独立构造 GitHub Release 兜底地址，
         防止 CNB 直链污染 update.githubUrl，导致 CNB 失败后仍重复请求 CNB。
      4) getRoutes()：CNB 直链作为第一路由；UpdateRoutePlanner 只接收 update.githubUrl，
         保证 CNB 失败后仍能回退 GitHub/OCI，不会把 GitHub 兜底 URL 替换成 CNB URL。
      5) startNextDownload()/CnbUpdateTransfer.java：仅 CNB APK 使用 4 路 Range 分段下载，
         解决单连接仅几百 KB/s；分段响应、总字节数和取消/清理均校验，失败仍走原有兜底。
      6) 最终逐方法校验真实更新顺序；已有但值错误的 CNB 常量也会按 config 自动纠正。
    约束：UpdateRoutePlanner 本身不动（签名/逻辑不变），GitHub 兜底链路完整保留；
         未勾选 sync_cnb 发布时 CNB 无 manifest，自动回退 GitHub，不影响现有更新。
    健壮性：用方法体正则精确匹配（不依赖整文件子串），写回后重新读盘验证，
           --force 模式跳过幂等判断强制重写。
    '''
    changed_any = False
    cnb_slug = str(config.get("CNB_REPO_SLUG", "")).strip()

    # ---------- A. Updater.java ----------
    rel_path = os.path.join("app", "src", "main", "java", "com", "fongmi", "android", "tv", "Updater.java")
    full_path = os.path.join(REPO_ROOT, rel_path)
    if not os.path.exists(full_path):
        print(f"[SKIP] {rel_path} 不存在（继续执行 Github.java 修改）")
    else:
        with open(full_path, "r", encoding="utf-8") as f:
            content = f.read()
        original = content
        # 仅在检测到历史污染字符 \u0001 时才清洗，避免静默修改合法文件
        if "\u0001" in content:
            print(f"[WARN] {rel_path}: 检测到控制字符 \\u0001，执行清洗")
            content = "".join(ch for ch in content if ch >= " " or ch in "\n\r\t")

        # A1. getUpdate()：逐行扫描 + 大括号深度定位方法体（不依赖精确缩进/正则，兼容任意格式）
        lines = content.split('\n')
        gu_start = None
        for i, line in enumerate(lines):
            if 'private Update getUpdate(String channel)' in line:
                gu_start = i
                break
        if gu_start is not None:
            depth = 0
            gu_end = None
            for i in range(gu_start, len(lines)):
                depth += lines[i].count('{') - lines[i].count('}')
                if depth == 0 and i > gu_start:
                    gu_end = i
                    break
            if gu_end is not None:
                gu_body = '\n'.join(lines[gu_start:gu_end+1])
                # 幂等判断：只有当 getCnbMirrorAsset 在方法中排在 getChannelAsset 之前
                # （即 CNB 是第一个被检查的源）才认为是 CNB 优先。
                # 旧代码 beta 分支里也有 getCnbMirrorAsset，但排在 GitHub 之后，必须替换。
                pos_cnb = gu_body.find('getCnbMirrorAsset')
                pos_gh  = gu_body.find('getChannelAsset')
                already_cnb_first = (pos_cnb >= 0 and (pos_gh < 0 or pos_cnb < pos_gh))
                if already_cnb_first and not FORCE_MODE:
                    print(f"[SKIP] {rel_path}: getUpdate() 已是 CNB 优先")
                else:
                    _before = content
                    indent = lines[gu_start][:len(lines[gu_start]) - len(lines[gu_start].lstrip())]
                    new_method = [
                        f'{indent}private Update getUpdate(String channel) {{',
                        f'{indent}    String manifestName = getManifestName(channel);',
                        f'{indent}    Update cnb = readUpdate(channel, Github.getCnbMirrorAsset(manifestName), SOURCE_CNB, GITHUB_API_HEADERS, null);',
                        f'{indent}    if (cnb.hasManifest()) return cnb;',
                        f'{indent}    Update update = readUpdate(channel, Github.getChannelAsset(manifestName), SOURCE_GITHUB, GITHUB_API_HEADERS, null);',
                        f'{indent}    if (update.hasManifest()) return update;',
                        f'{indent}    if (Update.CHANNEL_BETA.equals(channel)) return getGithubBetaUpdate(channel);',
                        f'{indent}    update = readUpdate(channel, Github.getGithubLatestAsset(manifestName), SOURCE_GITHUB, GITHUB_API_HEADERS, null);',
                        f'{indent}    if (update.hasManifest()) return update;',
                        f'{indent}    return getGithubStableUpdate(channel);',
                        f'{indent}}}',
                    ]
                    lines = lines[:gu_start] + new_method + lines[gu_end+1:]
                    content = '\n'.join(lines)
                    if content != _before:
                        _missing = [p for p in
                                    ['private Update getUpdate(String channel)',
                                     'Github.getCnbMirrorAsset(manifestName)',
                                     'Github.getChannelAsset(manifestName)',
                                     'Github.getGithubLatestAsset(manifestName)',
                                     'getGithubBetaUpdate(channel)',
                                     'getGithubStableUpdate(channel)']
                                    if p not in content]
                        if _missing:
                            raise RuntimeError(
                                f"[FATAL] {rel_path}: getUpdate() 注入后模式校验失败，缺失：{_missing}。")
                        print(f"[OK] {rel_path}: getUpdate() 改为 CNB 优先 → GitHub update-channel → GitHub API 兜底")
                        changed_any = True
                    else:
                        print(f"[SKIP] {rel_path}: getUpdate() 已是 CNB 优先（--force 下形态不变）")
            else:
                print(f"[WARN] {rel_path}: getUpdate() 方法未找到闭合大括号，请人工检查")
        else:
            print(f"[WARN] {rel_path}: 未找到 getUpdate() 方法，请人工检查 Updater.java 结构")

        # A2. parseDownloads()：逐行扫描定位 update.apkUrl 行，在其后插入 apkField 判断
        already_apkfield = "String apkField = update.apk;" in content
        if already_apkfield and not FORCE_MODE:
            print(f"[SKIP] {rel_path}: parseDownloads() 已是 CNB 直链优先")
        else:
            # --force 且已有 apkField 时，先移除旧块（避免重复插入导致编译错误）
            if already_apkfield and FORCE_MODE:
                apf_start = None
                for i, line in enumerate(lines):
                    if 'String apkField = update.apk;' in line:
                        apf_start = i
                        break
                if apf_start is not None:
                    depth = 0
                    apf_end = apf_start
                    for i in range(apf_start, len(lines)):
                        if 'if (' in lines[i] or 'if(' in lines[i]:
                            depth += 1
                        if '}' in lines[i]:
                            depth -= 1
                            if depth <= 0:
                                apf_end = i
                                break
                    lines = lines[:apf_start] + lines[apf_end+1:]
                    content = '\n'.join(lines)
            pd_idx = None
            for i, line in enumerate(lines):
                if 'update.apkUrl = update.githubUrl;' in line:
                    pd_idx = i
                    break
            if pd_idx is not None:
                _before = content
                indent = lines[pd_idx][:len(lines[pd_idx]) - len(lines[pd_idx].lstrip())]
                insertion = [
                    f'{indent}String apkField = update.apk;',
                    f'{indent}if (apkField != null && apkField.startsWith("https://cnb.cool/")) {{',
                    f'{indent}    update.apkUrl = apkField;',
                    f'{indent}}}',
                ]
                lines = lines[:pd_idx+1] + insertion + lines[pd_idx+1:]
                content = '\n'.join(lines)
                if content != _before:
                    # 注入后模式校验：apkField 声明 + CNB 直链判断必须成对出现
                    _missing = [p for p in
                                ['String apkField = update.apk;',
                                 'apkField != null && apkField.startsWith("https://cnb.cool/")',
                                 'update.apkUrl = apkField;']
                                if p not in content]
                    if _missing:
                        raise RuntimeError(
                            f"[FATAL] {rel_path}: parseDownloads() 注入后模式校验失败，缺失：{_missing}。"
                            f"请检查 Updater.java 上游结构或本脚本 A2 逻辑。")
                    print(f"[OK] {rel_path}: parseDownloads() APK 下载改为 CNB Release 直链优先（GitHub 兜底）")
                    changed_any = True
                else:
                    print(f"[SKIP] {rel_path}: parseDownloads() 已是 CNB 直链优先（--force 下形态不变）")
            elif already_apkfield and FORCE_MODE:
                print(f"[SKIP] {rel_path}: parseDownloads() 已是 CNB 直链优先（--force 下形态不变）")
            else:
                print(f"[WARN] {rel_path}: 未找到 update.apkUrl = update.githubUrl; 行，请人工检查")

        # A2a. getGithubApkUrl()：GitHub 兜底地址必须独立构造。
        # CNB manifest 的 apk 字段是 CNB Release 直链；若直接返回该绝对 URL，
        # update.githubUrl 也会被污染成 CNB，CNB 失败后便没有真正的 GitHub 兜底。
        github_apk_start = None
        for i, line in enumerate(lines):
            if 'private String getGithubApkUrl(Update update)' in line:
                github_apk_start = i
                break
        github_apk_ready = False
        if github_apk_start is not None:
            depth = 0
            github_apk_end = None
            for i in range(github_apk_start, len(lines)):
                depth += lines[i].count('{') - lines[i].count('}')
                if depth == 0 and i > github_apk_start:
                    github_apk_end = i
                    break
            if github_apk_end is not None:
                github_apk_body = '\n'.join(lines[github_apk_start:github_apk_end+1])
                github_apk_ready = (
                    'Github.getGithubReleaseAsset(update.name, getFileName(apk, update.channel))' in github_apk_body
                    and 'if (apk.startsWith("http://")' not in github_apk_body
                )
                if not github_apk_ready or FORCE_MODE:
                    _before_github_apk = content
                    indent = lines[github_apk_start][:len(lines[github_apk_start]) - len(lines[github_apk_start].lstrip())]
                    new_github_apk_method = [
                        f'{indent}private String getGithubApkUrl(Update update) {{',
                        f'{indent}    String apk = TextUtils.isEmpty(update.apk) ? getDefaultApkName(update.channel) : update.apk;',
                        f'{indent}    return TextUtils.isEmpty(update.name) ? "" : Github.getGithubReleaseAsset(update.name, getFileName(apk, update.channel));',
                        f'{indent}}}',
                    ]
                    lines = lines[:github_apk_start] + new_github_apk_method + lines[github_apk_end+1:]
                    content = '\n'.join(lines)
                    if content != _before_github_apk:
                        print(f"[OK] {rel_path}: getGithubApkUrl() 始终构造独立 GitHub Release 兜底地址")
                        changed_any = True
                    else:
                        print(f"[SKIP] {rel_path}: getGithubApkUrl() 已是独立 GitHub Release 兜底")
            else:
                print(f"[WARN] {rel_path}: getGithubApkUrl() 未找到闭合大括号，请人工检查")
        else:
            print(f"[WARN] {rel_path}: 未找到 getGithubApkUrl() 方法，请人工检查")

        # A2b. getApkUrl()：CNB 源缺文件名时按 Release tag 构造 CNB 直链；GitHub Release 仅兜底。
        apkurl_start = None
        for i, line in enumerate(lines):
            if 'private String getApkUrl(Update update, String source)' in line:
                apkurl_start = i
                break
        target_apkurl_ready = (
            'SOURCE_CNB.equals(source) && !TextUtils.isEmpty(update.name)' in content
            and 'Github.getCnbReleaseAsset(update.name,' in content
            and 'Github.getCnbAsset(apk)' not in content
        )
        if apkurl_start is not None and (not target_apkurl_ready or FORCE_MODE):
            depth = 0
            apkurl_end = None
            for i in range(apkurl_start, len(lines)):
                depth += lines[i].count('{') - lines[i].count('}')
                if depth == 0 and i > apkurl_start:
                    apkurl_end = i
                    break
            if apkurl_end is not None:
                _before_apkurl = content
                apkurl_indent = lines[apkurl_start][:len(lines[apkurl_start]) - len(lines[apkurl_start].lstrip())]
                apkurl_body_indent = apkurl_indent + '    '
                new_apkurl_method = [
                    f'{apkurl_indent}private String getApkUrl(Update update, String source) {{',
                    f'{apkurl_body_indent}String apk = TextUtils.isEmpty(update.apk) ? getDefaultApkName(update.channel) : update.apk;',
                    f'{apkurl_body_indent}if (SOURCE_GITHUB.equals(source) && !TextUtils.isEmpty(update.name)) return Github.getGithubReleaseAsset(update.name, getFileName(apk, update.channel));',
                    f'{apkurl_body_indent}if (apk.startsWith("http://") || apk.startsWith("https://")) return apk;',
                    f'{apkurl_body_indent}if (SOURCE_CNB.equals(source) && !TextUtils.isEmpty(update.name)) return Github.getCnbReleaseAsset(update.name, getFileName(apk, update.channel));',
                    f'{apkurl_body_indent}return Github.getGithubLatestAsset(apk);',
                    f'{apkurl_indent}}}',
                ]
                lines = lines[:apkurl_start] + new_apkurl_method + lines[apkurl_end+1:]
                content = '\n'.join(lines)
                if content != _before_apkurl:
                    _missing_apkurl = [p for p in
                                        ['SOURCE_CNB.equals(source) && !TextUtils.isEmpty(update.name)',
                                         'Github.getCnbReleaseAsset(update.name, getFileName(apk, update.channel))']
                                        if p not in content]
                    if 'Github.getCnbAsset(apk)' in content:
                        _missing_apkurl.append('旧 Github.getCnbAsset(apk) 兜底仍存在')
                    if _missing_apkurl:
                        raise RuntimeError(
                            f"[FATAL] {rel_path}: getApkUrl() 注入后模式校验失败，缺失：{_missing_apkurl}。")
                    print(f"[OK] {rel_path}: getApkUrl() CNB Release 直链优先，GitHub Release 仅兜底")
                    changed_any = True
                else:
                    print(f"[SKIP] {rel_path}: getApkUrl() 已是 CNB Release 直链优先（--force 下形态不变）")
            else:
                print(f"[WARN] {rel_path}: getApkUrl() 方法未找到闭合大括号，跳过 APK 下载地址修复")
        elif apkurl_start is None:
            print(f"[WARN] {rel_path}: 未找到 getApkUrl() 方法，请人工检查 CNB 下载兜底")

        # A3. getRoutes()：逐行扫描定位，自动注入 CNB 第一路由判断
        planner_uses_github_fallback = (
            re.search(r'UpdateRoutePlanner\.plan\([^\n]*update\.githubUrl', content) is not None
            and re.search(r'UpdateRoutePlanner\.plan\([^\n]*update\.apkUrl', content) is None
        )
        already_cnb_route = (
            'String cnbUrl = update.apkUrl;' in content
            and 'cnbUrl.startsWith("https://cnb.cool/")' in content
            and planner_uses_github_fallback
        )
        if already_cnb_route and not FORCE_MODE:
            print(f"[SKIP] {rel_path}: getRoutes() 已具备 CNB 第一路由（GitHub/OCI 兜底）")
        else:
            # A1/A2 可能已经通过正则改写过 content；这里必须重新切分行，
            # 不能继续使用函数开头的旧 lines，否则行号/缩进会错位（曾把 12 空格
            # 的 CNB 路由块按陈旧位置插成 24 空格）。
            lines = content.split('\n')
            gr_idx = None
            gr_mode = None  # 'addAll' | 'return_routes' | 'return_plan'
            for i, line in enumerate(lines):
                if 'routes.addAll(UpdateRoutePlanner.plan' in line:
                    for j in range(max(0, i-30), i):
                        if 'getRoutes' in lines[j]:
                            gr_idx = i
                            gr_mode = 'addAll'
                            break
                    if gr_idx is not None:
                        break
            if gr_idx is None:
                for i, line in enumerate(lines):
                    if 'return UpdateRoutePlanner.plan' in line:
                        for j in range(max(0, i-30), i):
                            if 'getRoutes' in lines[j]:
                                gr_idx = i
                                gr_mode = 'return_plan'
                                break
                        if gr_idx is not None:
                            break
            if gr_idx is None:
                for i, line in enumerate(lines):
                    if 'return routes;' in line:
                        for j in range(max(0, i-30), i):
                            if 'getRoutes' in lines[j]:
                                gr_idx = i
                                gr_mode = 'return_routes'
                                break
                        if gr_idx is not None:
                            break
            if gr_idx is not None:
                # --force 且已有 cnbUrl 块时，先移除旧块（避免重复插入）
                if already_cnb_route and FORCE_MODE:
                    cnb_start = None
                    for i, line in enumerate(lines):
                        if 'String cnbUrl = update.apkUrl;' in line:
                            cnb_start = i
                            break
                    if cnb_start is not None:
                        # 用注释/字符串感知的块定位删除完整 if 块，避免旧计数器
                        # 被 URL、字符串或注释中的 '}' 干扰而删少/删多。
                        if_idx = None
                        for k in range(cnb_start, min(cnb_start + 6, len(lines))):
                            if re.search(r'\bif\s*\(.*cnbUrl', lines[k]):
                                if_idx = k
                                break
                        cnb_end = _gradle_block_end(lines, if_idx) if if_idx is not None else None
                        if cnb_end is None:
                            cnb_end = cnb_start
                        lines = lines[:cnb_start] + lines[cnb_end + 1:]
                        content = '\n'.join(lines)
                        # 移除后重新定位 gr_idx（行号可能变了）
                        gr_idx = None
                        for i, line in enumerate(lines):
                            if 'routes.addAll(UpdateRoutePlanner.plan' in line:
                                for j in range(max(0, i-30), i):
                                    if 'getRoutes' in lines[j]:
                                        gr_idx = i
                                        break
                                if gr_idx is not None:
                                    break
                        if gr_idx is None:
                            for i, line in enumerate(lines):
                                if 'return routes;' in line:
                                    for j in range(max(0, i-30), i):
                                        if 'getRoutes' in lines[j]:
                                            gr_idx = i
                                            break
                                    if gr_idx is not None:
                                        break
                _before = content
                # 注入块的缩进以同方法内稳定的 routes 声明/return 为准，不能信任
                # planner 行自身的历史缩进（旧版本脚本可能把它错误加深到 24 空格）。
                indent = None
                for k in range(gr_idx, max(-1, gr_idx - 40), -1):
                    if (re.search(r'\bList<UpdateTarget>\s+routes\b', lines[k])
                            or re.search(r'\breturn\s+routes\s*;', lines[k])):
                        indent = lines[k][:len(lines[k]) - len(lines[k].lstrip())]
                        break
                if indent is None:
                    indent = lines[gr_idx][:len(lines[gr_idx]) - len(lines[gr_idx].lstrip())]
                _skip_reason = None
                if gr_mode == 'return_plan':
                    # 格式：return UpdateRoutePlanner.plan(..., update.githubUrl, ...);
                    # 替换为：创建列表 + CNB 第一路由 + addAll(继续用 update.githubUrl) + return routes
                    # 注意：return 语句可能跨行（参数折行），先合并成完整语句再转换，
                    #       避免只取首行导致生成括号残缺/参数丢失的坏代码（历史教训）
                    # 首行也必须 strip：后续会统一添加 indent，否则会把原缩进重复拼接。
                    stmt = lines[gr_idx].strip()
                    stmt_end = gr_idx
                    while stmt_end < len(lines) - 1 and not stmt.rstrip().endswith(';'):
                        stmt_end += 1
                        stmt += ' ' + lines[stmt_end].strip()
                    if not stmt.rstrip().endswith(';'):
                        _skip_reason = (f"return UpdateRoutePlanner.plan 语句扫描到文件末尾仍未以分号闭合"
                                        f"（首行：{lines[gr_idx].strip()[:60]}）")
                    else:
                        new_line = stmt.replace('update.apkUrl', 'update.githubUrl')
                        new_line = new_line.replace('return UpdateRoutePlanner.plan',
                                                    'routes.addAll(UpdateRoutePlanner.plan')
                        # addAll( 比原 return 多一层左括号，需补右括号闭合 addAll，并保留语句分号
                        new_line = new_line.rstrip()[:-1] + ');'
                        replacement = [
                            f'{indent}List<UpdateTarget> routes = new ArrayList<>();',
                            f'{indent}String cnbUrl = update.apkUrl;',
                            f'{indent}if (cnbUrl != null && cnbUrl.startsWith("https://cnb.cool/")) {{',
                            f'{indent}    routes.add(UpdateTarget.github(cnbUrl));',
                            f'{indent}}}',
                            f'{indent}{new_line}',
                            f'{indent}return routes;',
                        ]
                        lines = lines[:gr_idx] + replacement + lines[stmt_end+1:]
                else:
                    # 格式：routes.addAll(...) 或 return routes;
                    # CNB 只用于前面的第一路由；UpdateRoutePlanner 兜底必须继续使用 update.githubUrl。
                    for k, planner_line in enumerate(lines):
                        if 'UpdateRoutePlanner.plan(' in planner_line and 'update.apkUrl' in planner_line:
                            lines[k] = planner_line.replace('update.apkUrl', 'update.githubUrl')
                    # 自愈历史版本留下的过深缩进；只规整首行，避免影响多行参数续行。
                    if gr_mode == 'addAll' and 0 <= gr_idx < len(lines):
                        lines[gr_idx] = indent + lines[gr_idx].lstrip()
                    cnb_route_code = [
                        f'{indent}String cnbUrl = update.apkUrl;',
                        f'{indent}if (cnbUrl != null && cnbUrl.startsWith("https://cnb.cool/")) {{',
                        f'{indent}    routes.add(UpdateTarget.github(cnbUrl));',
                        f'{indent}}}',
                    ]
                    lines = lines[:gr_idx] + cnb_route_code + lines[gr_idx:]
                content = '\n'.join(lines)
                if _skip_reason:
                    print(f"[WARN] {rel_path}: 跳过 getRoutes() CNB 注入——{_skip_reason}（请人工检查后处理）")
                elif content != _before:
                    # 注入后模式校验：routes 声明 + CNB 路由块 + 兜底 addAll/return 必须成对存在
                    _missing = [p for p in
                                ['List<UpdateTarget> routes',
                                 'String cnbUrl = update.apkUrl;',
                                 'cnbUrl.startsWith("https://cnb.cool/")',
                                 'routes.add(UpdateTarget.github(cnbUrl))']
                                if p not in content]
                    _planner_lines = [x for x in lines if 'UpdateRoutePlanner.plan(' in x]
                    if (not _planner_lines
                            or any('update.apkUrl' in x for x in _planner_lines)
                            or all('update.githubUrl' not in x for x in _planner_lines)):
                        _missing.append('UpdateRoutePlanner 兜底必须使用 update.githubUrl，不能使用 update.apkUrl')
                    if _missing:
                        raise RuntimeError(
                            f"[FATAL] {rel_path}: getRoutes() 注入后模式校验失败，缺失：{_missing}。"
                            f"请检查 Updater.java 上游结构或本脚本 A3 逻辑。")
                    print(f"[OK] {rel_path}: getRoutes() CNB 第一路由 + GitHub/OCI 兜底（planner 保留 update.githubUrl）")
                    changed_any = True
                else:
                    print(f"[SKIP] {rel_path}: getRoutes() 已具备 CNB 第一路由（--force 下形态不变）")
            else:
                print(f"[WARN] {rel_path}: getRoutes() 未找到注入点（routes.addAll / return plan / return routes），请人工检查")

        # A4. 确保生成代码依赖的 import 存在（List / ArrayList / CnbUpdateTransfer）
        _needed_imports = []
        if 'import com.fongmi.android.tv.update.CnbUpdateTransfer;' not in content:
            _needed_imports.append('import com.fongmi.android.tv.update.CnbUpdateTransfer;')
        if 'import java.util.List;' not in content:
            _needed_imports.append('import java.util.List;')
        if 'import java.util.ArrayList;' not in content:
            _needed_imports.append('import java.util.ArrayList;')
        if _needed_imports:
            _lines = content.split('\n')
            _last_import_idx = -1
            for _i, _line in enumerate(_lines):
                if _line.strip().startswith('import '):
                    _last_import_idx = _i
            if _last_import_idx >= 0:
                _insert_at = _last_import_idx + 1
            else:
                # 无 import 时插到 package 声明之后
                _insert_at = 0
                for _i, _line in enumerate(_lines):
                    if _line.strip().startswith('package '):
                        _insert_at = _i + 1
                        break
            _lines = _lines[:_insert_at] + _needed_imports + _lines[_insert_at:]
            content = '\n'.join(_lines)
            print(f"[OK] {rel_path}: 补充 import {', '.join(_needed_imports)}")

        # A4b. startNextDownload()：仅 CNB 使用 4 路 Range 下载器，其他源保持原实现。
        lines = content.split('\n')
        transfer_start = None
        for i, line in enumerate(lines):
            if 'private void startNextDownload()' in line:
                transfer_start = i
                break
        if transfer_start is None:
            raise RuntimeError(f"[FATAL] {rel_path}: 未找到 startNextDownload()，无法安全接入 CNB 分段下载")
        depth = 0
        transfer_end = None
        for i in range(transfer_start, len(lines)):
            depth += lines[i].count('{') - lines[i].count('}')
            if depth == 0 and i > transfer_start:
                transfer_end = i
                break
        if transfer_end is None:
            raise RuntimeError(f"[FATAL] {rel_path}: startNextDownload() 未找到闭合大括号")
        transfer_indent = lines[transfer_start][:len(lines[transfer_start]) - len(lines[transfer_start].lstrip())]
        new_transfer_method = [
            f'{transfer_indent}private void startNextDownload() {{',
            f'{transfer_indent}    if (routes == null || routeIndex >= routes.size()) return;',
            f'{transfer_indent}    UpdateTarget target = routes.get(routeIndex++);',
            f'{transfer_indent}    long expectedSize = selected == null ? 0 : selected.size;',
            f'{transfer_indent}    if (target.kind == UpdateTarget.Kind.OCI) {{',
            f'{transfer_indent}        transfer = new OciUpdateTransfer(target, getFile());',
            f'{transfer_indent}    }} else if (target.url.startsWith("https://cnb.cool/") && expectedSize > 0) {{',
            f'{transfer_indent}        transfer = new CnbUpdateTransfer(target.url, getFile(), expectedSize);',
            f'{transfer_indent}    }} else {{',
            f'{transfer_indent}        transfer = new HttpUpdateTransfer(target.url, getFile(), expectedSize);',
            f'{transfer_indent}    }}',
            f'{transfer_indent}    transfer.start(this);',
            f'{transfer_indent}}}',
        ]
        lines = lines[:transfer_start] + new_transfer_method + lines[transfer_end+1:]
        new_content = '\n'.join(lines)
        if new_content != content:
            changed_any = True
            print(f"[OK] {rel_path}: 仅 CNB APK 启用 4 路 Range 下载，GitHub/OCI 保持原下载器")
        else:
            print(f"[SKIP] {rel_path}: CNB 分段下载接入已是目标状态")
        content = new_content

        # A5. 写入独立 CNB 下载器。即使 --force 重复执行也只保留这一份类定义。
        cnb_transfer_rel = os.path.join("app", "src", "main", "java", "com", "fongmi", "android", "tv", "update", "CnbUpdateTransfer.java")
        cnb_transfer_path = os.path.join(REPO_ROOT, cnb_transfer_rel)
        cnb_transfer_original = ""
        if os.path.exists(cnb_transfer_path):
            with open(cnb_transfer_path, "r", encoding="utf-8") as f:
                cnb_transfer_original = f.read()
        _java_sanity_check(CNB_UPDATE_TRANSFER_JAVA, cnb_transfer_rel)
        if cnb_transfer_original != CNB_UPDATE_TRANSFER_JAVA:
            os.makedirs(os.path.dirname(cnb_transfer_path), exist_ok=True)
            with open(cnb_transfer_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(CNB_UPDATE_TRANSFER_JAVA)
            with open(cnb_transfer_path, "r", encoding="utf-8") as f:
                cnb_transfer_verify = f.read()
            if cnb_transfer_verify != CNB_UPDATE_TRANSFER_JAVA:
                raise RuntimeError(f"[FATAL] {cnb_transfer_rel}: CNB 分段下载器写盘后内容不一致")
            changed_any = True
            print(f"[OK] {cnb_transfer_rel}: 4 路 Range 分段下载器已写入并读盘核验")
        else:
            print(f"[SKIP] {cnb_transfer_rel}: 4 路 Range 分段下载器已存在且内容一致")

        # 写回前健全性校验：括号平衡 / import 完整 / 语句收尾，不通过则脚本直接失败
        if content != original:
            _java_sanity_check(content, rel_path)

        # 写回 + 读盘验证（确保修改真正落盘，避免假阳性）
        if content != original:
            with open(full_path, "w", encoding="utf-8") as f:
                f.write(content)
            # 验证：重新读取文件，确认关键代码确实存在
            with open(full_path, "r", encoding="utf-8") as f:
                verify = f.read()
            v1 = "getCnbMirrorAsset(manifestName)" in verify
            v2 = "String apkField = update.apk;" in verify
            v3 = verify.find("getCnbMirrorAsset") < verify.find("getChannelAsset")
            v4 = ("getCnbReleaseAsset(update.name," in verify
                  and "Github.getCnbAsset(apk)" not in verify)
            v5 = (re.search(r'UpdateRoutePlanner\.plan\([^\n]*update\.githubUrl', verify) is not None
                  and re.search(r'UpdateRoutePlanner\.plan\([^\n]*update\.apkUrl', verify) is None)
            if v1 and v2 and v3 and v4 and v5:
                print(f"[VERIFY] {rel_path}: 写回验证通过（CNB manifest/APK 优先 + GitHub/OCI 兜底完整）")
            else:
                print(f"[ERROR] {rel_path}: 写回验证失败！cnbMirror={v1}, apkField={v2}, cnbFirst={v3}, cnbReleaseUrl={v4}, githubFallback={v5}")
                _fail(f"{rel_path}: 写回验证失败（CNB 优先 / CNB 直链 / GitHub 兜底未全部落地）")
                if AUTO_ROLLBACK:
                    with open(full_path, "w", encoding="utf-8") as f:
                        f.write(original)
                    print(f"[ROLLBACK] {rel_path}: 已自动还原为修改前内容（不影响构建）")
                changed_any = False
        elif changed_any:
            # --force 会先删除旧代码块再按模板重建；若重建结果与原文件完全一致，
            # 最终不会写盘。各子步骤的“已处理”标记可能仍为 True，这里统一归一化，
            # 避免把幂等重写误报成内部错误。
            print(f"[SKIP] {rel_path}: 强制重写结果与现有内容一致，无需写回")
            changed_any = False

    # ---------- B. Github.java：CNB_MANIFEST 常量自愈 + CNB_RELEASE_DOWNLOAD + getCnbReleaseAsset ----------
    github_rel = os.path.join("app", "src", "main", "java", "com", "fongmi", "android", "tv", "utils", "Github.java")
    github_path = os.path.join(REPO_ROOT, github_rel)
    if not os.path.exists(github_path):
        print(f"[SKIP] {github_rel} 不存在")
    else:
        with open(github_path, "r", encoding="utf-8") as f:
            g_content = f.read()
        g_original = g_content
        # 仅在检测到历史污染字符 \u0001 时才清洗
        if "\u0001" in g_content:
            print(f"[WARN] {github_rel}: 检测到控制字符 \\u0001，执行清洗")
            g_content = "".join(ch for ch in g_content if ch >= " " or ch in "\n\r\t")

        # B1+B2. CNB_MANIFEST + CNB_RELEASE_DOWNLOAD 常量：逐行扫描（不依赖缩进，兼容无缩进格式）
        # 即使常量已经存在，也必须核对完整值；否则从旧 fork/旧配置升级时会因“已存在”而继续指向错误仓库。
        g_lines = g_content.split('\n')
        has_manifest = any('private static final String CNB_MANIFEST' in line for line in g_lines)
        has_release = any('private static final String CNB_RELEASE_DOWNLOAD' in line for line in g_lines)
        manifest_base = (
            f"https://cnb.cool/{cnb_slug}/-/git/raw/main/apk"
            if cnb_slug
            else "https://cnb.cool/fish2035/webhtv-release/-/git/raw/main/apk"
        )
        release_base = (
            f"https://cnb.cool/{cnb_slug}/-/releases/download"
            if cnb_slug
            else "https://cnb.cool/fish2035/webhtv-release/-/releases/download"
        )
        manifest_matches = f'private static final String CNB_MANIFEST = "{manifest_base}";' in g_content
        release_matches = f'private static final String CNB_RELEASE_DOWNLOAD = "{release_base}";' in g_content
        _g_before = g_content

        if not manifest_matches or FORCE_MODE:
            # 常量不存在、值不匹配或 --force 时，先移除旧声明再写入当前 config 的唯一目标值。
            if has_manifest:
                g_lines = [line for line in g_lines if 'private static final String CNB_MANIFEST' not in line]
            # 找到 CNB_RELEASE_DOWNLOAD 行，在其前面插入 CNB_MANIFEST
            rd_idx = None
            for i, line in enumerate(g_lines):
                if 'private static final String CNB_RELEASE_DOWNLOAD' in line:
                    rd_idx = i
                    break
            if rd_idx is not None:
                indent = g_lines[rd_idx][:len(g_lines[rd_idx]) - len(g_lines[rd_idx].lstrip())]
                new_line = f'{indent}private static final String CNB_MANIFEST = "{manifest_base}";'
                g_lines = g_lines[:rd_idx] + [new_line] + g_lines[rd_idx:]
            else:
                # 找不到 CNB_RELEASE_DOWNLOAD，在 public class Github { 后面插入
                for i, line in enumerate(g_lines):
                    if 'public class Github' in line:
                        indent = line[:len(line) - len(line.lstrip())]
                        new_line = f'{indent}private static final String CNB_MANIFEST = "{manifest_base}";'
                        g_lines = g_lines[:i+1] + [new_line] + g_lines[i+1:]
                        break
            g_content = '\n'.join(g_lines)
            print(f"[OK] {github_rel}: CNB_MANIFEST 常量已{'纠正/重建' if not manifest_matches else '强制更新'}（{manifest_base}）")
            if not cnb_slug:
                print(f"[WARN] {github_rel}: CNB_REPO_SLUG 未配置，CNB_MANIFEST 暂用旧地址，请检查")
        else:
            print(f"[SKIP] {github_rel}: CNB_MANIFEST 已准确指向 {cnb_slug}")

        if not release_matches or FORCE_MODE:
            g_lines = g_content.split('\n')
            # 常量不存在、值不匹配或 --force 时，先移除旧声明再写入当前 config 的唯一目标值。
            if has_release:
                g_lines = [line for line in g_lines if 'private static final String CNB_RELEASE_DOWNLOAD' not in line]
            # 找到 CNB_MANIFEST 行，在其后面插入 CNB_RELEASE_DOWNLOAD
            mf_idx = None
            for i, line in enumerate(g_lines):
                if 'private static final String CNB_MANIFEST' in line:
                    mf_idx = i
                    break
            if mf_idx is not None:
                indent = g_lines[mf_idx][:len(g_lines[mf_idx]) - len(g_lines[mf_idx].lstrip())]
                new_line = f'{indent}private static final String CNB_RELEASE_DOWNLOAD = "{release_base}";'
                g_lines = g_lines[:mf_idx+1] + [new_line] + g_lines[mf_idx+1:]
            else:
                for i, line in enumerate(g_lines):
                    if 'public class Github' in line:
                        indent = line[:len(line) - len(line.lstrip())]
                        new_line = f'{indent}private static final String CNB_RELEASE_DOWNLOAD = "{release_base}";'
                        g_lines = g_lines[:i+1] + [new_line] + g_lines[i+1:]
                        break
            g_content = '\n'.join(g_lines)
            print(f"[OK] {github_rel}: CNB_RELEASE_DOWNLOAD 常量已设置")
            if not cnb_slug:
                print(f"[WARN] {github_rel}: CNB_REPO_SLUG 未配置，CNB_RELEASE_DOWNLOAD 暂用旧地址，请检查")

        if g_content != _g_before:
            changed_any = True

        # B3. getCnbReleaseAsset 方法：逐行扫描定位 getCnbMirrorAsset，在其后插入（不依赖缩进）
        if "public static String getCnbReleaseAsset" not in g_content or FORCE_MODE:
            g_lines = g_content.split('\n')
            # FORCE_MODE 时先移除已存在的 getCnbReleaseAsset 方法
            if FORCE_MODE:
                rel_start = None
                for i, line in enumerate(g_lines):
                    if 'public static String getCnbReleaseAsset(String tag, String name)' in line:
                        rel_start = i
                        break
                if rel_start is not None:
                    depth = 0
                    rel_end = None
                    for i in range(rel_start, len(g_lines)):
                        depth += g_lines[i].count('{') - g_lines[i].count('}')
                        if depth == 0 and i > rel_start:
                            rel_end = i
                            break
                    if rel_end is not None:
                        # 移除方法及其前的空行
                        while rel_start > 0 and not g_lines[rel_start-1].strip():
                            rel_start -= 1
                        g_lines = g_lines[:rel_start] + g_lines[rel_end+1:]
                        g_content = '\n'.join(g_lines)
            # 找到 getCnbMirrorAsset 方法的结束位置
            mirror_start = None
            for i, line in enumerate(g_lines):
                if 'public static String getCnbMirrorAsset(String name)' in line:
                    mirror_start = i
                    break
            if mirror_start is not None:
                depth = 0
                mirror_end = None
                for i in range(mirror_start, len(g_lines)):
                    depth += g_lines[i].count('{') - g_lines[i].count('}')
                    if depth == 0 and i > mirror_start:
                        mirror_end = i
                        break
                if mirror_end is not None:
                    _before_g = g_content
                    indent = g_lines[mirror_start][:len(g_lines[mirror_start]) - len(g_lines[mirror_start].lstrip())]
                    new_method = [
                        '',
                        f'{indent}public static String getCnbReleaseAsset(String tag, String name) {{',
                        f'{indent}    return CNB_RELEASE_DOWNLOAD + "/" + tag + "/" + name;',
                        f'{indent}}}',
                    ]
                    g_lines = g_lines[:mirror_end+1] + new_method + g_lines[mirror_end+1:]
                    g_content = '\n'.join(g_lines)
                    if g_content != _before_g:
                        print(f"[OK] {github_rel}: getCnbReleaseAsset 方法已添加")
                        changed_any = True
                    else:
                        print(f"[SKIP] {github_rel}: getCnbReleaseAsset 方法已存在（--force 下形态不变）")
                else:
                    print(f"[WARN] {github_rel}: getCnbMirrorAsset 方法未找到闭合大括号，跳过 getCnbReleaseAsset 注入")
            else:
                print(f"[WARN] {github_rel}: 未找到 getCnbMirrorAsset 方法，跳过 getCnbReleaseAsset 注入")

        # 写回前健全性校验
        if g_content != g_original:
            _java_sanity_check(g_content, github_rel)

        # 写回 + 读盘验证
        g_changed = (g_content != g_original)
        if g_changed:
            with open(github_path, "w", encoding="utf-8") as f:
                f.write(g_content)
            with open(github_path, "r", encoding="utf-8") as f:
                g_verify = f.read()
            v1 = "private static final String CNB_MANIFEST" in g_verify
            v2 = "CNB_RELEASE_DOWNLOAD" in g_verify
            v3 = "getCnbReleaseAsset" in g_verify
            if v1 and v2 and v3:
                print(f"[VERIFY] {github_rel}: 写回验证通过（CNB_MANIFEST + CNB_RELEASE_DOWNLOAD + getCnbReleaseAsset）")
            else:
                print(f"[ERROR] {github_rel}: 写回验证失败！CNB_MANIFEST={v1}, CNB_RELEASE_DOWNLOAD={v2}, getCnbReleaseAsset={v3}")
                _fail(f"{github_rel}: 写回验证失败（CNB_MANIFEST / CNB_RELEASE_DOWNLOAD 未落地）")
                if AUTO_ROLLBACK:
                    with open(github_path, "w", encoding="utf-8") as f:
                        f.write(g_original)
                    print(f"[ROLLBACK] {github_rel}: 已自动还原为修改前内容（不影响构建）")

    # ---------- C. 最终功能校验：即使本次无需写入，也必须验证真实更新链路 ----------
    # 不能只凭“存在某个常量/某段代码”就判定成功。这里逐方法核对：
    # CNB raw manifest 优先 → CNB APK 第一路由 → 独立 GitHub/OCI 兜底。
    if os.path.exists(full_path) and os.path.exists(github_path):
        with open(full_path, "r", encoding="utf-8") as f:
            u_verify = f.read()
        with open(github_path, "r", encoding="utf-8") as f:
            g_verify = f.read()

        def _method_body(source, signature):
            start = source.find(signature)
            if start < 0:
                return ""
            brace = source.find('{', start)
            if brace < 0:
                return ""
            depth = 0
            for pos in range(brace, len(source)):
                if source[pos] == '{':
                    depth += 1
                elif source[pos] == '}':
                    depth -= 1
                    if depth == 0:
                        return source[start:pos+1]
            return ""

        errors = []
        expected_manifest = f"https://cnb.cool/{cnb_slug}/-/git/raw/main/apk" if cnb_slug else ""
        expected_release = f"https://cnb.cool/{cnb_slug}/-/releases/download" if cnb_slug else ""
        if not cnb_slug:
            errors.append("CNB_REPO_SLUG 为空，无法确定更新仓库")
        if not expected_manifest or f'CNB_MANIFEST = "{expected_manifest}"' not in g_verify:
            errors.append(f"CNB_MANIFEST 未准确指向 {expected_manifest or '配置的 CNB 仓库'}")
        if not expected_release or f'CNB_RELEASE_DOWNLOAD = "{expected_release}"' not in g_verify:
            errors.append(f"CNB_RELEASE_DOWNLOAD 未准确指向 {expected_release or '配置的 CNB Release'}")
        if 'public static String getCnbReleaseAsset(String tag, String name)' not in g_verify:
            errors.append("Github.java 缺少 getCnbReleaseAsset(tag, name)")

        get_update = _method_body(u_verify, 'private Update getUpdate(String channel)')
        cnb_manifest_pos = get_update.find('Github.getCnbMirrorAsset(manifestName)')
        github_manifest_pos = get_update.find('Github.getChannelAsset(manifestName)')
        if (cnb_manifest_pos < 0 or github_manifest_pos < 0
                or cnb_manifest_pos > github_manifest_pos
                or 'if (cnb.hasManifest()) return cnb;' not in get_update):
            errors.append("getUpdate() 未做到 CNB manifest 优先并在有效时直接返回")

        github_apk = _method_body(u_verify, 'private String getGithubApkUrl(Update update)')
        if ('Github.getGithubReleaseAsset(update.name, getFileName(apk, update.channel))' not in github_apk
                or 'if (apk.startsWith("http://")' in github_apk):
            errors.append("getGithubApkUrl() 可能把 CNB 直链误作 GitHub 兜底")

        apk_url = _method_body(u_verify, 'private String getApkUrl(Update update, String source)')
        if 'if (apk.startsWith("http://") || apk.startsWith("https://")) return apk;' not in apk_url:
            errors.append("getApkUrl() 未保留 manifest 中的 CNB APK 直链")
        if 'SOURCE_CNB.equals(source)' not in apk_url or 'Github.getCnbReleaseAsset(update.name,' not in apk_url:
            errors.append("getApkUrl() 缺少按 tag 构造 CNB Release APK 地址的兜底")
        if 'Github.getGithubLatestAsset(apk)' not in apk_url:
            errors.append("getApkUrl() 缺少 GitHub latest 最终兜底")

        routes = _method_body(u_verify, 'private List<UpdateTarget> getRoutes(Update update)')
        cnb_route_pos = routes.find('routes.add(UpdateTarget.github(cnbUrl))')
        planner_pos = routes.find('UpdateRoutePlanner.plan(')
        if ('String cnbUrl = update.apkUrl;' not in routes
                or 'cnbUrl.startsWith("https://cnb.cool/")' not in routes
                or cnb_route_pos < 0 or planner_pos < 0 or cnb_route_pos > planner_pos):
            errors.append("getRoutes() 未把 CNB APK 放在实际下载路由第一位")
        if 'update.githubUrl' not in routes or re.search(r'UpdateRoutePlanner\.plan\([^\n]*update\.apkUrl', routes):
            errors.append("getRoutes() 的 GitHub/OCI 兜底未独立使用 update.githubUrl")

        if 'import com.fongmi.android.tv.update.CnbUpdateTransfer;' not in u_verify:
            errors.append("Updater.java 缺少 CnbUpdateTransfer 导入，会在 javac 阶段报 cannot find symbol")
        start_next = _method_body(u_verify, 'private void startNextDownload()')
        if ('new CnbUpdateTransfer(target.url, getFile(), expectedSize)' not in start_next
                or 'target.url.startsWith("https://cnb.cool/") && expectedSize > 0' not in start_next
                or 'new HttpUpdateTransfer(target.url, getFile(), expectedSize)' not in start_next
                or 'new OciUpdateTransfer(target, getFile())' not in start_next):
            errors.append("startNextDownload() 未做到仅 CNB 分段加速并保留 GitHub/OCI 原下载器")
        cnb_transfer_verify_path = os.path.join(REPO_ROOT, cnb_transfer_rel)
        if not os.path.exists(cnb_transfer_verify_path):
            errors.append("缺少独立 CNB 分段下载器 CnbUpdateTransfer.java")
        else:
            with open(cnb_transfer_verify_path, "r", encoding="utf-8") as f:
                cnb_transfer_verify = f.read()
            required_transfer_patterns = [
                'private static final int CONNECTIONS = 4;',
                'header("Range", range)',
                'if (response.code() != 206)',
                'if (downloaded.get() != expectedSize)',
                'if (rangeBytes != rangeSize)',
                'new HttpUpdateTransfer(url, file, expectedSize)',
            ]
            missing_transfer = [p for p in required_transfer_patterns if p not in cnb_transfer_verify]
            if missing_transfer or cnb_transfer_verify != CNB_UPDATE_TRANSFER_JAVA:
                errors.append("CnbUpdateTransfer.java 缺少 4 路 Range/大小校验/单线程回退或内容与模板不一致")

        if errors:
            for error in errors:
                print(f"[ERROR] CNB 更新链路：{error}")
            _fail("CNB 更新链路最终校验失败：" + "；".join(errors))
        else:
            print("[VERIFY] CNB 更新链路完整生效：CNB raw manifest → CNB Release APK → GitHub/OCI 兜底")
            print(f"[CNB] 清单浏览页：https://cnb.cool/{cnb_slug}/-/tree/main/apk")
            print(f"[CNB] 实际清单地址：{expected_manifest}/<渠道>.json")
            print(f"[CNB] 实际 APK 地址：{expected_release}/<版本标签>/<安装包>.apk")

    if changed_any:
        return True
    print("[SKIP] 更新机制已是目标状态（CNB 优先 + CNB 直连下载 + 路由兜底）")
    return False


# ---------------------------------------------------------------- 9. CNB 脚本
def modify_cnb_release_script(config):
    """修改 sync-cnb-release.sh：

    1) CNB_REPO_SLUG 统一为「环境变量优先 + 正确默认值」形式：
         CNB_REPO_SLUG="${CNB_REPO_SLUG:-<你的slug>}"
       这样 workflow env 传入时用 env，未传时也默认指向你的 CNB 仓库，
       彻底消除 workflow 仍是旧 slug（fish2035/webhtv-release）时克隆错仓库的问题。
    2) 兜底替换脚本内任何残留的旧 slug / 旧 URL。
    3) 写盘后给脚本加可执行位（chmod +x），双保险避免 Permission denied。
    """
    cnb_repo_slug = config.get("CNB_REPO_SLUG", "")
    if not cnb_repo_slug:
        print("[SKIP] CNB_REPO_SLUG 未配置")
        return False
    old_slug = "fish2035/webhtv-release"
    cnb_repo_url = f"https://cnb.cool/{cnb_repo_slug}.git"
    candidates = [
        os.path.join(REPO_ROOT, "github", "scripts", "sync-cnb-release.sh"),
        os.path.join(REPO_ROOT, ".github", "scripts", "sync-cnb-release.sh"),
        os.path.join(REPO_ROOT, "scripts", "sync-cnb-release.sh"),
        os.path.join(REPO_ROOT, "sync-cnb-release.sh"),
    ]
    script_path = next((p for p in candidates if os.path.exists(p)), None)
    if not script_path:
        print("[SKIP] 未找到 sync-cnb-release.sh")
        return False
    with open(script_path, "r", encoding="utf-8") as f:
        content = f.read()
    original = content

    # 1) 统一 slug 赋值为 env 优先 + 正确默认（兼容硬编码、单引号、${:-} 三种写法）
    desired_slug_line = f'CNB_REPO_SLUG="${{CNB_REPO_SLUG:-{cnb_repo_slug}}}"'
    content, n_slug = re.subn(
        r'''CNB_REPO_SLUG=(?:"\$\{CNB_REPO_SLUG:-[^}]*\}"|'[^']*'|"[^"]*"|'\'\$\{CNB_REPO_SLUG:-[^}]*\}\''|[^\s#]+)''',
        desired_slug_line,
        content,
        count=1,
    )
    # 2) 兜底：替换任何残留旧 slug / 旧 URL（注释、默认值等）
    content = content.replace(old_slug, cnb_repo_slug)
    content = content.replace(f"https://cnb.cool/{cnb_repo_slug}.git".replace(cnb_repo_slug, old_slug), cnb_repo_url)

    changed = content != original
    if changed or n_slug:
        with open(script_path, "w", encoding="utf-8", newline="") as f:
            f.write(content)
    # 3) 无论内容是否变化，都确保可执行位存在（消除 exit 126 的根因之一）
    try:
        cur_mode = os.stat(script_path).st_mode
        os.chmod(script_path, cur_mode | 0o111)
    except OSError:
        pass

    # 校验：脚本里不能再残留旧 slug
    if old_slug in content:
        print(f"[WARN] sync-cnb-release.sh 仍残留旧 slug {old_slug}，请人工检查")
    if changed or n_slug:
        print(f"[OK] sync-cnb-release.sh: CNB_REPO_SLUG -> env 优先默认 {cnb_repo_slug}，并已 chmod +x")
        return True
    print(f"[SKIP] sync-cnb-release.sh: slug 已是目标值（已确保 chmod +x）")
    return False


# ---------------------------------------------------------------- 7. gradle.properties 内存参数固化
def ensure_gradle_properties(config=None):
    """
    将 R8 内存参数固化到 gradle.properties（幂等，已存在且值正确则不改动）。

    背景：R8 OOM（java.lang.OutOfMemoryError: Java heap space）曾因堆内存不足 +
          多 ABI 并行 worker 触发。内存配置只保留 gradle.properties 单一权威：
            org.gradle.jvmargs   = -Xmx5g（堆） / MaxMetaspaceSize=1g / UTF-8
            org.gradle.workers.max = 1（R8/javac 等大内存任务串行）
            android.r8.maxWorkers = 1（R8 内部线程上限）
          workflow 不再注入 GRADLE_OPTS（由 modify_workflow_files 清理），
          避免双源冲突导致 OOM 反复出现。
    策略：缺失的键自动补充；已存在但值与目标不一致的键更新为目标值（固化）。
    """
    gp_rel = os.path.join("gradle.properties")
    gp_path = os.path.join(REPO_ROOT, gp_rel)
    if not os.path.exists(gp_path):
        print(f"[SKIP] {gp_rel} 不存在，无法固化内存参数")
        return False

    expected = {
        'org.gradle.jvmargs': '-Xmx5g -XX:MaxMetaspaceSize=1g -Dfile.encoding=UTF-8',
        'org.gradle.workers.max': '1',
        'android.r8.maxWorkers': '1',
    }
    with open(gp_path, "r", encoding="utf-8") as f:
        content = f.read()
    original = content
    lines = content.split('\n')

    # 解析现有键值（跳过注释/空行；值去掉行尾 # 注释）
    found = {}
    for _i, _line in enumerate(lines):
        _stripped = _line.strip()
        if not _stripped or _stripped.startswith('#') or '=' not in _stripped:
            continue
        _key, _, _value = _stripped.partition('=')
        _key = _key.strip()
        _value = _value.strip().split(' #')[0].strip()
        if _key in expected:
            found[_key] = (_i, _value)

    changed_any = False
    for _key, _want in expected.items():
        if _key not in found:
            lines.append(f'{_key}={_want}')
            print(f"[OK] {gp_rel}: 补充 {_key}={_want}")
            changed_any = True
        elif found[_key][1] != _want:
            lines[found[_key][0]] = f'{_key}={_want}'
            print(f"[OK] {gp_rel}: 更新 {_key}（{found[_key][1]} -> {_want}）")
            changed_any = True
        else:
            print(f"[SKIP] {gp_rel}: {_key} 已固化")

    if changed_any:
        new_content = '\n'.join(lines)
        # 确保有说明注释头（幂等）
        if 'Gradle daemon' not in new_content:
            new_content = (
                '# Gradle daemon 堆内存（R8 跑在 daemon 内，这是关键）\n'
                '# 5g 堆 + workers.max=1 使 R8/javac 串行，避免多 ABI 构建 OOM\n'
                '# 内存配置唯一权威：gradle.properties，workflow 不注入 GRADLE_OPTS\n'
                + new_content
            )
        if new_content != original:
            with open(gp_path, "w", encoding="utf-8") as f:
                f.write(new_content)
            # 读盘验证
            with open(gp_path, "r", encoding="utf-8") as f:
                verify = f.read()
            _ok = all(f'{k}={v}' in verify for k, v in expected.items())
            if _ok:
                print(f"[VERIFY] {gp_rel}: 写回验证通过（内存参数已固化）")
                return True
            print(f"[ERROR] {gp_rel}: 写回验证失败！请检查文件内容")
            _fail(f"{gp_rel}: 写回验证失败（内存参数未落地）")
            if AUTO_ROLLBACK:
                with open(gp_path, "w", encoding="utf-8") as f:
                    f.write(original)
                print(f"[ROLLBACK] {gp_rel}: 已自动还原为修改前内容（不影响构建）")
            return False
    return False


# ---------------------------------------------------------------- 7b. 工作流 yml
def modify_workflow_files(config):
    """
    修改 .github/workflows/android-release.yml 与 cnb-release-sync.yml：
      - 替换 CNB_REPO_SLUG / CNB_REPO_URL
      - 清理 Build four release APKs 步骤中残留的 GRADLE_OPTS（内存统一由
        gradle.properties 控制，消除双源，防止 R8 OOM 反复出现）
      - setup-android 显式 packages / Install Android packages 步骤
      - 脚本调用前注入 chmod +x（修复 Permission denied）
      - publish_oci 输入项默认改为 false；sync_cnb 输入项默认改为 true
    注意：全部使用标准英文半角减号，杜绝 U+2011 非法字符。
    """
    cnb_repo_slug = config.get("CNB_REPO_SLUG", "")
    if not cnb_repo_slug:
        print("[SKIP] CNB_REPO_SLUG 未配置，跳过工作流修改")
        return False
    cnb_repo_url = f"https://cnb.cool/{cnb_repo_slug}.git"
    # 读取项目 compileSdk，用于 setup-android 显式 packages（排除已废弃的 tools 包）
    compile_sdk = 34
    for _bp in [os.path.join(REPO_ROOT, "app", "build.gradle"),
                os.path.join(REPO_ROOT, "app", "build.gradle.kts")]:
        if os.path.exists(_bp):
            with open(_bp, "r", encoding="utf-8") as _f:
                _bt = _f.read()
            _m = re.search(r'compileSdk(?:Version)?\s*=?\s*["\']?(\d+)', _bt)
            if _m:
                compile_sdk = int(_m.group(1))
                break
    workflow_files = [
        os.path.join(".github", "workflows", "android-release.yml"),
        os.path.join(".github", "workflows", "cnb-release-sync.yml"),
    ]
    changed_any = False
    for rel_path in workflow_files:
        full_path = os.path.join(REPO_ROOT, rel_path)
        if not os.path.exists(full_path):
            print(f"[SKIP] {rel_path} 不存在")
            continue
        with open(full_path, "r", encoding="utf-8") as f:
            content = f.read()
        original = content

        # 替换 CNB 变量：精确匹配旧值 fish2035/webhtv-release，不破坏 ${{ }} 模板表达式
        old_slug = "fish2035/webhtv-release"
        old_url = f"https://cnb.cool/{old_slug}.git"
        new_url = cnb_repo_url
        # 1) 简单赋值：CNB_REPO_SLUG: fish2035/webhtv-release
        content = re.sub(
            r'(CNB_REPO_SLUG:\s*)' + re.escape(old_slug) + r'(\s*$)',
            rf'\g<1>{cnb_repo_slug}\g<2>',
            content, flags=re.MULTILINE,
        )
        # 2) 简单赋值：CNB_REPO_URL: https://...
        content = re.sub(
            r'(CNB_REPO_URL:\s*)' + re.escape(old_url) + r'(\s*$)',
            rf'\g<1>{new_url}\g<2>',
            content, flags=re.MULTILINE,
        )
        # 3) cnb-release-sync.yml 中 || 'old-slug' }} 模板默认值
        content = re.sub(
            r"(\|\s*\|\s*')" + re.escape(old_slug) + r"('\s*\}\})",
            rf"\g<1>{cnb_repo_slug}\g<2>",
            content,
        )
        # 4) || 'https://old-url.git' }} 模板默认值
        content = re.sub(
            r"(\|\s*\|\s*')" + re.escape(old_url) + r"('\s*\}\})",
            rf"\g<1>{new_url}\g<2>",
            content,
        )
        # 5) description 文案中的 blank = old-slug / old-url
        content = re.sub(
            r'(blank\s*=\s*)' + re.escape(old_slug),
            rf'\g<1>{cnb_repo_slug}',
            content,
        )
        content = re.sub(
            r'(blank\s*=\s*)' + re.escape(old_url),
            rf'\g<1>{new_url}',
            content,
        )

        # setup-android：纯逐行扫描定位 uses 行（不依赖正则，兼容任意 YAML 格式/缩进）
        # 第一步：setup-android@v3 只设环境 + platform-tools（不含已废弃的 tools）
        # 第二步：单独步骤手动 sdkmanager 安装 platforms / build-tools
        crlf = '\r\n' in content
        if crlf:
            content = content.replace('\r\n', '\n')
        wf_lines = content.split('\n')
        sa_idx = None
        for i, line in enumerate(wf_lines):
            if 'android-actions/setup-android@' in line and 'uses:' in line:
                sa_idx = i
                break
        has_sa = sa_idx is not None
        if sa_idx is not None:
            sa_line = wf_lines[sa_idx]
            sa_indent = sa_line[:len(sa_line) - len(sa_line.lstrip())]
            sa_dash = '- ' if sa_line.lstrip().startswith('- ') else ''
            sa_key = sa_indent + ('  ' if sa_dash else '')
            # 幂等判断：逐行检查 uses 行后 5 行内是否已有 with: + packages: platform-tools
            already_with = False
            for j in range(sa_idx+1, min(sa_idx+6, len(wf_lines))):
                if wf_lines[j].strip().startswith('with:'):
                    for k in range(j+1, min(j+4, len(wf_lines))):
                        if 'packages' in wf_lines[k] and 'platform-tools' in wf_lines[k]:
                            already_with = True
                            break
                    break
            if already_with and not FORCE_MODE:
                print(f"[SKIP] {rel_path}: setup-android 已显式 packages=platform-tools")
            else:
                _before = content
                # 吞掉旧的 with 块（紧跟 uses 行的 with: 及其后缩进更深的行）
                j = sa_idx + 1
                if j < len(wf_lines) and wf_lines[j].strip().startswith('with:'):
                    j += 1
                    while j < len(wf_lines) and wf_lines[j].strip() and \
                            len(wf_lines[j]) - len(wf_lines[j].lstrip()) > len(sa_key):
                        j += 1
                new_sa_lines = [
                    f'{sa_indent}{sa_dash}uses: android-actions/setup-android@v3',
                    f'{sa_key}with:',
                    f'{sa_key}  packages: \'platform-tools\'',
                ]
                wf_lines = wf_lines[:sa_idx] + new_sa_lines + wf_lines[j:]
                content = '\n'.join(wf_lines)
                if content != _before:
                    print(f"[OK] {rel_path}: setup-android 显式 packages=platform-tools（排除 tools）")
                    # 第二步：检查是否已有 "Install Android packages" 步骤，没有则插入
                    if 'Install Android packages' not in content:
                        install_step = (
                            f'{sa_indent}- name: Install Android packages\n'
                            f'{sa_indent}  run: |\n'
                            f'{sa_indent}    sdkmanager "platform-tools" '
                            f'"platforms;android-{compile_sdk}" '
                            f'"build-tools;{compile_sdk}.0.0"\n'
                        )
                        anchor = (f'{sa_indent}{sa_dash}uses: android-actions/setup-android@v3\n'
                                  f'{sa_key}with:\n'
                                  f'{sa_key}  packages: \'platform-tools\'\n')
                        content = content.replace(anchor, anchor + install_step, 1)
                        print(f"[OK] {rel_path}: 插入 Install Android packages 步骤（compileSdk={compile_sdk}）")
                else:
                    print(f"[SKIP] {rel_path}: setup-android 已显式 packages=platform-tools（--force 下形态不变）")
        else:
            print(f"[WARN] {rel_path}: 未找到 android-actions/setup-android 步骤，"
                  f"请确认 workflow 中的 setup 步骤写法后手动修改")
        if crlf:
            content = content.replace('\n', '\r\n')
        # 修复脚本可执行权限：Windows 推送或 git 丢失 +x 位时，直接 ./script.sh 会
        # 报 "Permission denied"（exit 126）。最稳妥做法（与仓库 publish-oci 步骤一致）：
        # 用 `bash <script>` 显式调用，完全不依赖文件可执行位；同时补一行 chmod +x 双保险。
        if "sync-cnb-release.sh" in content and "bash .github/scripts/sync-cnb-release.sh" not in content:
            # 把「仅含缩进 + 裸路径」的调用行替换为 chmod + bash 显式调用。
            # 已带 bash 前缀的行因为 .github 前有 bash 字样，天然不匹配本正则。
            pat_call = re.compile(
                r'^([ \t]*)\.github/scripts/sync-cnb-release\.sh([ \t]*)$',
                re.MULTILINE,
            )
            content, n_call = pat_call.subn(
                lambda m: f"{m.group(1)}chmod +x .github/scripts/sync-cnb-release.sh 2>/dev/null || true\n"
                          f"{m.group(1)}bash .github/scripts/sync-cnb-release.sh{m.group(2)}",
                content,
            )
            if n_call:
                print(f"[OK] {rel_path}: sync 脚本改为 bash 显式调用 + chmod 双保险（修复 Permission denied exit 126）")
            else:
                print(f"[WARN] {rel_path}: 含 sync-cnb-release.sh 但未定位到裸调用行，请人工确认调用方式")

        # 仅对 android-release.yml 做 Gradle/CI 韧性修复。
        if rel_path.endswith("android-release.yml"):
            content, cache_fix_count = ensure_android_ci_cache_clean_step(content)
            if cache_fix_count:
                print(f"[OK] android-release.yml: 已补充或校正 stale Gradle module cache 清理步骤（{cache_fix_count} 行/块）")
            else:
                print("[SKIP] android-release.yml: Gradle module cache 清理步骤已存在且缩进正确")

            # 清理 GRADLE_OPTS：
            # 内存参数唯一权威是 gradle.properties（org.gradle.jvmargs / workers.max / r8.maxWorkers），
            # workflow 中残留的 GRADLE_OPTS 会造成双源冲突，是 R8 OOM 反复出现的根源之一。
            # 幂等清理：存在则整行移除，不存在则跳过。
            if "GRADLE_OPTS" in content:
                cleaned_lines = []
                removed = False
                for wline in content.split('\n'):
                    if wline.strip().startswith('GRADLE_OPTS:'):
                        removed = True
                        continue
                    cleaned_lines.append(wline)
                if removed:
                    content = '\n'.join(cleaned_lines)
                    print("[OK] android-release.yml: 已移除 GRADLE_OPTS（内存统一由 gradle.properties 控制，消除双源）")
                else:
                    print("[SKIP] android-release.yml: 检测到 GRADLE_OPTS 但未能按行移除，请人工检查")
            else:
                print("[SKIP] android-release.yml: 无 GRADLE_OPTS（内存由 gradle.properties 统一控制）")

            # 给 gradle 调用补 --stacktrace（幂等）：构建失败时打印完整堆栈，
            # 让 CI 日志直接定位出错 task/行，而不是只有 "Build failed"。
            # 仓库里 gradle 调用以「缩进 + --no-daemon」作为最后一个续行参数。
            if "--stacktrace" not in content:
                _st_lines = content.split("\n")
                _st_done = False
                for _i, _line in enumerate(_st_lines):
                    if _line.strip() == "--no-daemon":
                        _indent = _line[:len(_line) - len(_line.lstrip())]
                        _st_lines[_i] = f"{_indent}--no-daemon \\\n{_indent}--stacktrace"
                        _st_done = True
                if _st_done:
                    content = "\n".join(_st_lines)
                    print("[OK] android-release.yml: gradle 调用已补 --stacktrace（失败日志更清晰）")

            # publish_oci 输入项默认改为 false（GitHub Actions 触发时默认不打勾，需要时再手动勾选）
            # 用逐行扫描实现，零正则回溯风险，保证不卡死
            oci_lines = content.splitlines(keepends=True)
            oci_patched = False
            oci_found = False
            for i, line in enumerate(oci_lines):
                if line.strip().startswith("publish_oci:"):
                    oci_found = True
                    # 计算 publish_oci: 的缩进级别，扫描到下一个同级 key 为止
                    base_indent = len(line) - len(line.lstrip())
                    for j in range(i + 1, len(oci_lines)):
                        next_line = oci_lines[j]
                        # 空行跳过
                        if not next_line.strip():
                            continue
                        next_indent = len(next_line) - len(next_line.lstrip())
                        # 遇到同级或更高级别的 key，停止扫描
                        if next_indent <= base_indent and next_line.strip():
                            break
                        m_default = re.match(r'^(\s*default:\s*)(true|false)(\s*)$', next_line)
                        if m_default:
                            if m_default.group(2) == "true":
                                oci_lines[j] = m_default.group(1) + "false" + m_default.group(3)
                                oci_patched = True
                            break
            if oci_patched:
                content = "".join(oci_lines)
                print("[OK] android-release.yml: publish_oci 默认值已改为 false（默认不打勾）")
            else:
                if oci_found:
                    print("[SKIP] android-release.yml: publish_oci 默认值已是 false")
                else:
                    print("[WARN] android-release.yml: 未找到 publish_oci 输入项，跳过")

            # 注入「从 custom 脚本重新生成图标」步骤（幂等）：保证每次打包前都用提交的脚本
            # 重新生成全部图标（与 do_preview 同一个 render()），从结构上杜绝 APK 图标与预览不一致。
            _ICON_STEP_MARKER = "Regenerate icons from custom script"
            if _ICON_STEP_MARKER not in content:
                _icon_step = (
                    '\n'
                    '      - name: Regenerate icons from custom script\n'
                    '        run: |\n'
                    '          python3 -m pip install --upgrade Pillow numpy\n'
                    '          python3 - <<\'PY\'\n'
                    '          import importlib.util, sys\n'
                    '          spec = importlib.util.spec_from_file_location("lc", "custom/local_customize.py")\n'
                    '          m = importlib.util.module_from_spec(spec)\n'
                    '          sys.modules["lc"] = m\n'
                    '          spec.loader.exec_module(m)\n'
                    '          m.do_write(m.CONFIG.get("ICON_STYLE", "cat"))\n'
                    '          PY\n'
                )
                # 锚点：setup-python 步骤的 python-version 行（仅首个匹配）
                _anchor_pat = re.compile(
                    r'(^[ \t]*- name: Set up Python[^\n]*\n'
                    r'(?:[ \t]+[^\n]*\n)*?'
                    r'[ \t]+python-version:[^\n]*\n)',
                    re.MULTILINE,
                )
                _new_content, _n_ins = _anchor_pat.subn(
                    lambda mm: mm.group(1) + _icon_step, content, count=1)
                if _n_ins:
                    content = _new_content
                    print("[OK] android-release.yml: 已注入「Regenerate icons from custom script」步骤（打包前重生成图标）")
                else:
                    print("[WARN] android-release.yml: 未定位到 setup-python 步骤，图标重生成步骤需人工添加")
            else:
                # 步骤已存在：幂等升级 pip 依赖（旧版只装 Pillow，填满适配需 numpy）
                _old_pip = 'python3 -m pip install --upgrade Pillow\n'
                _new_pip = 'python3 -m pip install --upgrade Pillow numpy\n'
                if _old_pip in content and 'Pillow numpy' not in content:
                    content = content.replace(_old_pip, _new_pip, 1)
                    print("[OK] android-release.yml: 图标重生成步骤 pip 依赖升级为 Pillow numpy")
                else:
                    print("[SKIP] android-release.yml: 图标重生成步骤已存在且依赖完整")

            # sync_cnb 默认勾选：手动触发打包时默认把 APK 和 manifest 同步到 CNB；
            # 操作人员仍可在 Actions 触发界面取消勾选。
            sync_lines = content.splitlines(keepends=True)
            sync_patched = False
            sync_found = False
            for i, line in enumerate(sync_lines):
                if line.strip().startswith("sync_cnb:"):
                    sync_found = True
                    base_indent = len(line) - len(line.lstrip())
                    for j in range(i + 1, len(sync_lines)):
                        next_line = sync_lines[j]
                        if not next_line.strip():
                            continue
                        next_indent = len(next_line) - len(next_line.lstrip())
                        if next_indent <= base_indent and next_line.strip():
                            break
                        m_default = re.match(r'^(\s*default:\s*)(true|false)(\s*)$', next_line)
                        if m_default:
                            if m_default.group(2) == "false":
                                sync_lines[j] = m_default.group(1) + "true" + m_default.group(3)
                                sync_patched = True
                            break
            if sync_patched:
                content = "".join(sync_lines)
                print("[OK] android-release.yml: sync_cnb 默认值已改为 true（默认勾选同步 CNB）")
            elif sync_found:
                print("[SKIP] android-release.yml: sync_cnb 默认值已是 true")
            else:
                print("[WARN] android-release.yml: 未找到 sync_cnb 输入项，跳过默认勾选校验")

        if content != original:
            # 行级 split/join 可能丢掉文件末尾换行；按原文件风格补回，避免产生无关 diff。
            if original.endswith(("\r\n", "\n")) and not content.endswith("\n"):
                content += "\r\n" if crlf else "\n"
            # 写回前 YAML 解析校验：一旦破坏缩进，GitHub Actions 会直接 Invalid workflow file
            if not _yaml_looks_ok(rel_path, content):
                print(f"[FATAL] {rel_path}: 因 YAML 校验未通过，放弃写回（保留原文件，避免 CI 直接失败）")
                continue
            # newline="" 禁止 Windows 文本模式再次转换换行符，避免 LF 被写成 CRCRLF。
            with open(full_path, "w", encoding="utf-8", newline="") as f:
                f.write(content)
            # 读盘验证：确认关键修改确实落盘
            with open(full_path, "r", encoding="utf-8") as f:
                wf_verify = f.read()
            # setup-android 验证：如果没有该步骤则跳过；如果已有配置（本次未改）则不报错
            v_sa = (not has_sa) or ("packages:" in wf_verify and "platform-tools" in wf_verify)
            v_chmod = ("bash .github/scripts/sync-cnb-release.sh" in wf_verify
                       or "sync-cnb-release.sh" not in wf_verify)
            v_grace = "GRADLE_OPTS" not in wf_verify
            v_cnb = old_slug not in wf_verify  # 确保旧 slug 已被替换
            v_sync = ("sync_cnb:" not in wf_verify
                      or re.search(r'sync_cnb:\n(?:[ \t]+[^\n]*\n)*?[ \t]+default: true', wf_verify) is not None)
            v_gradle_cache = ("cache: gradle" not in wf_verify
                              or "Clear stale Gradle module cache" in wf_verify)
            if v_sa and v_chmod and v_grace and v_cnb and v_sync and v_gradle_cache:
                sa_note = "" if has_sa else "（无 setup-android 步骤，跳过该项验证）"
                print(f"[VERIFY] {rel_path}: 写回验证通过（CNB slug + chmod + setup-android + sync_cnb + Gradle 缓存韧性）{sa_note}")
            else:
                print(f"[ERROR] {rel_path}: 写回验证失败！CNB={v_cnb}, chmod={v_chmod}, GRADLE_OPTS={v_grace}, sync_cnb={v_sync}, gradleCache={v_gradle_cache}")
                _fail(f"{rel_path}: 写回验证失败（CNB/chmod/GRADLE_OPTS/sync_cnb/Gradle 缓存清理未全部落地）")
                if AUTO_ROLLBACK:
                    with open(full_path, "w", encoding="utf-8") as f:
                        f.write(original)
                    print(f"[ROLLBACK] {rel_path}: 校验失败，已自动还原为修改前内容（不影响构建）")
                    changed_any = True
                    continue
            changed_any = True
            print(f"[OK] {rel_path}: CNB 配置已更新（GRADLE_OPTS 已清理/保持无）")
        else:
            print(f"[SKIP] {rel_path}: 已是目标值")
    return changed_any


# ------------------------------------------------------------ 5c-1. 手机壁纸由TV壁纸转换
def sync_mobile_wallpaper_from_tv(config,
                                  tv_rel="app/src/leanback/res/drawable-nodpi/wallpaper_1.webp",
                                  mob_rel="app/src/mobile/res/drawable-nodpi/wallpaper_1.webp",
                                  tw=1080, th=1920,
                                  bird_x=600, bird_y=292):
    """把 TV(leanback) 横版 wallpaper_1（翠绿晨光，蜂鸟栖枝）100%原汁原味移植为手机竖版壁纸，
    写入 mobile 同名文件，使其成为手机版首装第一张默认壁纸（与 TV 首装一致）。

    纯裁剪移植（不增加任何元素、不合成、不模糊填充、不变形）：
      · 以蜂鸟中心 (bird_x,bird_y) 为正中心，从横版原图中裁出一个 9:16 竖幅；
      · 裁剪框取「以蜂鸟为中心且能完整放进源图」的最大尺寸，确保蜂鸟（含喙/尾/脚）完整；
      · 等比 LANCZOS 放大到 1080x1920，蜂鸟精确落在画布正中心。
    注：bird_x/bird_y 为该 leanback 壁纸中蜂鸟整体（含胸腹尾）的像素中心。
    每次运行重新生成，幂等；源文件缺失时仅告警不报错（不阻断其它定制）。
    """
    tv_path = os.path.join(REPO_ROOT, tv_rel)
    mob_path = os.path.join(REPO_ROOT, mob_rel)
    if not os.path.exists(tv_path):
        print(f"[WARN] 未找到 TV 壁纸源 {tv_rel}，跳过手机壁纸转换")
        return False
    try:
        src = Image.open(tv_path).convert("RGB")
        sw, sh = src.size
        r = tw / th

        # 以蜂鸟为中心、能完整放进源图的最大 9:16 裁剪框
        h_max = min(2 * min(bird_y, sh - bird_y),
                    2 * min(bird_x, sw - bird_x) / r,
                    sh)
        w_max = h_max * r
        # 以蜂鸟整数中心对称取整（保证蜂鸟像素中心==裁剪框中心，且结果可精确复现）
        half_w = int(round(w_max / 2))
        half_h = int(round(h_max / 2))
        x0i = int(bird_x) - half_w; x1i = int(bird_x) + half_w
        y0i = int(bird_y) - half_h; y1i = int(bird_y) + half_h
        crop = src.crop((x0i, y0i, x1i, y1i))
        out = crop.resize((tw, th), Image.LANCZOS)

        # 校验蜂鸟中心是否精确落在画布正中心
        cx = (bird_x - x0i) / (x1i - x0i) * tw
        cy = (bird_y - y0i) / (y1i - y0i) * th
        centered = abs(cx - tw / 2) <= 1.5 and abs(cy - th / 2) <= 1.5

        os.makedirs(os.path.dirname(mob_path), exist_ok=True)
        out.save(mob_path, "WEBP", quality=95, method=6)
        flag = "蜂鸟精确居中" if centered else "蜂鸟居中存在偏差"
        print(f"[OK] 手机壁纸 {mob_rel} 已由 TV {tv_rel} 纯裁剪移植（{tw}x{th}，裁剪{x1i-x0i}x{y1i-y0i}，{flag}，首装第一张默认）")
        return True
    except Exception as e:
        print(f"[WARN] 手机壁纸转换失败（不阻断）：{e}")
        return False


# ------------------------------------------------------------ 5c. 默认内置壁纸
def customize_default_wallpapers(config):
    """把经典内置壁纸 wallpaper_1/2/3 置顶为初始默认壁纸，并补中文名/主题色（幂等，可重复执行）。

    需求：
      · 全新安装首次打开，首页背景默认显示 wallpaper_1（WALL_GREEN=1）。
      · 「默认壁纸」循环顺序：TV(leanback) 1→3→2；手机(mobile) 1→2→3；
        经典壁纸循环完后，仍保留原有 27 张设计壁纸（不删减任何既有功能）。
      · 给 wallpaper_1/2/3 增加与设计壁纸一致的中文名称与主题色。
    改动文件：
      · Setting.java：新增 WALL_CLASSIC_2/3；DESIGN_WALLS 维持原序，
        DEFAULT_WALLS = flavor 经典序列 + 设计壁纸；getWall() 默认改为 WALL_GREEN；
        补 getBuiltInWallColor/getBuiltInWallName 的 1/2/3 分支。
      · CustomWallView.getDesignResId()：补 1/2/3 -> wallpaper_1/2/3。
      · 各 flavor 新增同包 WallFlavor.java 提供经典壁纸顺序（main 共享代码按 flavor 取序）。
    """
    changed_any = False
    setting_rel = os.path.join("app", "src", "main", "java", "com", "fongmi", "android", "tv", "setting", "Setting.java")
    wallview_rel = os.path.join("app", "src", "main", "java", "com", "fongmi", "android", "tv", "ui", "custom", "CustomWallView.java")

    def _brace_ok(text):
        depth = 0
        in_str = False
        esc = False
        for ch in text:
            if esc:
                esc = False
                continue
            if ch == "\\":
                esc = True
                continue
            if ch == '"':
                in_str = not in_str
                continue
            if in_str:
                continue
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
        return depth == 0

    def _patch(label, rel, edits):
        """edits: [(marker, old, new, ok_desc)]。任一锚点失败则整文件回滚，绝不留半改状态。"""
        nonlocal changed_any
        full = os.path.join(REPO_ROOT, rel)
        if not os.path.exists(full):
            print(f"[SKIP] 文件不存在: {rel}")
            return False
        with open(full, "r", encoding="utf-8") as f:
            original = f.read()
        content = original
        applied = 0
        for marker, old, new, ok_desc in edits:
            if marker in content:
                print(f"[SKIP] {os.path.basename(rel)}: 已包含 {marker.strip()}（{ok_desc}）")
                continue
            if old not in content:
                print(f"[FATAL] {rel}: 未找到锚点，跳过该文件修改以避免破坏构建：{ok_desc}")
                if AUTO_ROLLBACK:
                    with open(full, "w", encoding="utf-8", newline="\n") as f:
                        f.write(original)
                    print(f"[ROLLBACK] 已还原 {rel}")
                return _fail(f"{rel}: 未找到锚点（{ok_desc}）")
            content = content.replace(old, new, 1)
            applied += 1
            print(f"[OK] {os.path.basename(rel)}: {ok_desc}")
        if content != original:
            if not _brace_ok(content):
                print(f"[FATAL] {rel}: 花括号不平衡，放弃写回" + ("（自动回滚）" if AUTO_ROLLBACK else ""))
                if AUTO_ROLLBACK:
                    with open(full, "w", encoding="utf-8", newline="\n") as f:
                        f.write(original)
                return _fail(f"{rel}: 花括号不平衡，已放弃写回")
            with open(full, "w", encoding="utf-8", newline="\n") as f:
                f.write(content)
            # 读盘回验
            with open(full, "r", encoding="utf-8") as f:
                reread = f.read()
            for marker, _old, _new, _desc in edits:
                if marker not in reread:
                    print(f"[FATAL] {rel}: 写盘后回验缺少 {marker.strip()}")
                    return _fail(f"{rel}: 写盘后回验缺少 {marker.strip()}")
            changed_any = True
        return True

    # ---------- A. Setting.java ----------
    setting_edits = [
        (
            "WALL_CLASSIC_2 = 2",
            "    public static final int WALL_GREEN = 1;\n",
            "    public static final int WALL_GREEN = 1;\n"
            "    public static final int WALL_CLASSIC_2 = 2;   // 经典内置壁纸 wallpaper_2\n"
            "    public static final int WALL_CLASSIC_3 = 3;   // 经典内置壁纸 wallpaper_3\n",
            "新增 WALL_CLASSIC_2/3 常量",
        ),
        (
            "private static final int[] DESIGN_WALLS",
            "    private static final int[] DEFAULT_WALLS = {\n"
            "            WALL_DREAM_PURPLE, WALL_LAVENDER_CRYSTAL, WALL_PASTEL_PRISM, WALL_ROSE_VEIL, WALL_VIOLET_SMOKE,\n"
            "            WALL_NEON_BERRY, WALL_MIDNIGHT_MOON, WALL_NEON_CYBER, WALL_DEEP_SPACE_GLASS, WALL_GRAPHITE_SMOKE,\n"
            "            WALL_DAYLIGHT_MINIMAL, WALL_SKY_MINT, WALL_POLAR_LIGHT_GLASS, WALL_GLASS_GRADIENT, WALL_CRYSTAL_SKY,\n"
            "            WALL_BLUE_SILK, WALL_CYAN_CRYSTAL, WALL_MINT_GLACIER, WALL_AURORA_GLASS, WALL_DEEP_SEA,\n"
            "            WALL_LIQUID_CHROME, WALL_FOREST_MIST, WALL_EMERALD_AURORA, WALL_WARM_MOON_GLASS, WALL_PEACH_DAWN,\n"
            "            WALL_CHAMPAGNE_MIST, WALL_SUNSET_PRISM\n"
            "    };\n",
            "    // 设计壁纸（10..36）保持原有顺序与功能不变\n"
            "    private static final int[] DESIGN_WALLS = {\n"
            "            WALL_DREAM_PURPLE, WALL_LAVENDER_CRYSTAL, WALL_PASTEL_PRISM, WALL_ROSE_VEIL, WALL_VIOLET_SMOKE,\n"
            "            WALL_NEON_BERRY, WALL_MIDNIGHT_MOON, WALL_NEON_CYBER, WALL_DEEP_SPACE_GLASS, WALL_GRAPHITE_SMOKE,\n"
            "            WALL_DAYLIGHT_MINIMAL, WALL_SKY_MINT, WALL_POLAR_LIGHT_GLASS, WALL_GLASS_GRADIENT, WALL_CRYSTAL_SKY,\n"
            "            WALL_BLUE_SILK, WALL_CYAN_CRYSTAL, WALL_MINT_GLACIER, WALL_AURORA_GLASS, WALL_DEEP_SEA,\n"
            "            WALL_LIQUID_CHROME, WALL_FOREST_MIST, WALL_EMERALD_AURORA, WALL_WARM_MOON_GLASS, WALL_PEACH_DAWN,\n"
            "            WALL_CHAMPAGNE_MIST, WALL_SUNSET_PRISM\n"
            "    };\n\n"
            "    // 默认内置壁纸：经典 wallpaper_1/2/3 置顶（顺序按 TV/手机 flavor 由 WallFlavor 提供），其后保留全部设计壁纸\n"
            "    private static final int[] DEFAULT_WALLS = buildDefaultWalls();\n\n"
            "    private static int[] buildDefaultWalls() {\n"
            "        int[] classic = WallFlavor.classicIds();\n"
            "        int[] design = DESIGN_WALLS;\n"
            "        int[] all = new int[classic.length + design.length];\n"
            "        System.arraycopy(classic, 0, all, 0, classic.length);\n"
            "        System.arraycopy(design, 0, all, classic.length, design.length);\n"
            "        return all;\n"
            "    }\n",
            "DEFAULT_WALLS 改为 flavor 经典序列 + 设计壁纸",
        ),
        (
            'getInt("wall", WALL_GREEN)',
            "    public static int getWall() {\n"
            "        int wall = Prefers.getInt(\"wall\", WALL_DREAM_PURPLE);\n"
            "        return wall == WALL_GREEN || isLegacyColorWall(wall) ? WALL_DREAM_PURPLE : wall;\n"
            "    }\n",
            "    public static int getWall() {\n"
            "        // 初始安装默认显示经典壁纸 wallpaper_1（WALL_GREEN）；仅旧版纯色壁纸(5..9)回退到梦幻紫霞\n"
            "        int wall = Prefers.getInt(\"wall\", WALL_GREEN);\n"
            "        return isLegacyColorWall(wall) ? WALL_DREAM_PURPLE : wall;\n"
            "    }\n",
            "getWall() 初始默认改为 wallpaper_1",
        ),
        (
            "if (wall == WALL_CLASSIC_2) return 0xFF6A6BD8;",
            "    public static int getBuiltInWallColor(int wall) {\n"
            "        if (wall == WALL_AURORA_GLASS) return 0xFF2B8ECB;",
            "    public static int getBuiltInWallColor(int wall) {\n"
            "        if (wall == WALL_GREEN) return 0xFF40C090;\n"
            "        if (wall == WALL_CLASSIC_2) return 0xFF6A6BD8;\n"
            "        if (wall == WALL_CLASSIC_3) return 0xFF5E97B0;\n"
            "        if (wall == WALL_AURORA_GLASS) return 0xFF2B8ECB;",
            "补经典壁纸主题色 1/2/3",
        ),
        (
            'if (wall == WALL_CLASSIC_2) return "紫蓝渐变";',
            "    public static String getBuiltInWallName(int wall) {\n"
            '        if (wall == WALL_AURORA_GLASS) return "蓝紫流光";',
            "    public static String getBuiltInWallName(int wall) {\n"
            '        if (wall == WALL_GREEN) return "翠绿晨光";\n'
            '        if (wall == WALL_CLASSIC_2) return "紫蓝渐变";\n'
            '        if (wall == WALL_CLASSIC_3) return "梦幻光斑";\n'
            '        if (wall == WALL_AURORA_GLASS) return "蓝紫流光";',
            "补经典壁纸中文名称 1/2/3",
        ),
    ]
    _patch("Setting.java", setting_rel, setting_edits)

    # ---------- B. CustomWallView.java：getDesignResId 补 1/2/3 ----------
    wallview_edits = [
        (
            "case Setting.WALL_CLASSIC_2 -> R.drawable.wallpaper_2;",
            "        return switch (wall) {\n"
            "            case Setting.WALL_AURORA_GLASS -> R.drawable.wallpaper_design_10_aurora_glass;",
            "        return switch (wall) {\n"
            "            case Setting.WALL_GREEN -> R.drawable.wallpaper_1;\n"
            "            case Setting.WALL_CLASSIC_2 -> R.drawable.wallpaper_2;\n"
            "            case Setting.WALL_CLASSIC_3 -> R.drawable.wallpaper_3;\n"
            "            case Setting.WALL_AURORA_GLASS -> R.drawable.wallpaper_design_10_aurora_glass;",
            "getDesignResId() 补 wallpaper_1/2/3 映射",
        ),
    ]
    _patch("CustomWallView.java", wallview_rel, wallview_edits)

    # ---------- C. 各 flavor 的 WallFlavor.java（经典壁纸顺序）----------
    pkg_dir = os.path.join("app", "src", "{flavor}", "java", "com", "fongmi", "android", "tv", "setting")
    flavors = {
        "leanback": ("TV(leanback)：wallpaper_1 -> wallpaper_3 -> wallpaper_2",
                     "        return new int[]{Setting.WALL_GREEN, Setting.WALL_CLASSIC_3, Setting.WALL_CLASSIC_2};"),
        "mobile": ("手机(mobile)：wallpaper_1 -> wallpaper_2 -> wallpaper_3",
                   "        return new int[]{Setting.WALL_GREEN, Setting.WALL_CLASSIC_2, Setting.WALL_CLASSIC_3};"),
    }
    for flavor, (desc, order_line) in flavors.items():
        rel = os.path.join(pkg_dir.format(flavor=flavor), "WallFlavor.java")
        full = os.path.join(REPO_ROOT, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        body = (
            "package com.fongmi.android.tv.setting;\n\n"
            "/**\n"
            " * 各 flavor 默认内置经典壁纸（wallpaper_1/2/3）的循环顺序。\n"
            f" * {desc}。\n"
            " * 由 Setting.buildDefaultWalls() 拼到默认壁纸列表最前，设计壁纸顺序与功能保持不变。\n"
            " * 该类按 flavor 各提供一份（main 共享代码按编译 flavor 取对应顺序）。\n"
            " */\n"
            "final class WallFlavor {\n\n"
            "    private WallFlavor() {\n"
            "    }\n\n"
            "    static int[] classicIds() {\n"
            + order_line + "\n"
            "    }\n"
            "}\n"
        )
        if os.path.exists(full):
            with open(full, "r", encoding="utf-8") as f:
                old_body = f.read()
            if "classicIds" in old_body and order_line.strip() in old_body:
                print(f"[SKIP] {flavor}/WallFlavor.java 已存在且顺序正确")
                continue
        with open(full, "w", encoding="utf-8", newline="\n") as f:
            f.write(body)
        print(f"[OK] 写入 {rel}（{desc}）")
        changed_any = True

    # ---------- D. 资源存在性硬校验（缺图直接报错，避免编译失败）----------
    for flavor in ("leanback", "mobile"):
        res_dir = os.path.join(REPO_ROOT, "app", "src", flavor, "res", "drawable-nodpi")
        for n in (1, 2, 3):
            p = os.path.join(res_dir, f"wallpaper_{n}.webp")
            if not os.path.exists(p):
                print(f"[FATAL] 缺少内置壁纸资源: {os.path.relpath(p, REPO_ROOT)}")
                changed_any = False
    return changed_any


# ------------------------------------------------------------ 清理重复脚本
def cleanup_duplicate_scripts():
    """确保 custom/ 目录下只有【当前这一个】Python 脚本 local_customize.py。

    自动删除：
      · 历史遗留的备份脚本，如「local_customize - 副本.py」及其它多余的 *.py；
      · custom/__pycache__ 缓存目录。
    保留：当前正在运行的脚本本身、config.env（配置文件，非脚本）、diy.yml、图片素材。
    """
    try:
        self_name = os.path.basename(os.path.abspath(__file__))
    except Exception:
        self_name = "local_customize.py"
    keep = {self_name, "local_customize.py"}
    # 只做「移走备份」而不是 os.remove：万一 custom/ 里放着自己写的辅助脚本，直接删不可恢复；
    # 移进备份目录既能保持「custom/ 下只有一个脚本」的初衷，又能随时取回。
    backup_dir = os.path.join(CUSTOM_DIR, ".removed-backup", time.strftime("%Y%m%d-%H%M%S"))
    moved = []
    removed = []
    if os.path.isdir(CUSTOM_DIR):
        for name in os.listdir(CUSTOM_DIR):
            full = os.path.join(CUSTOM_DIR, name)
            if name.endswith(".py") and os.path.isfile(full) and name not in keep:
                try:
                    os.makedirs(backup_dir, exist_ok=True)
                    shutil.move(full, os.path.join(backup_dir, name))
                    moved.append(name)
                except Exception as e:
                    print(f"[WARN] 无法移走多余脚本 {name}: {e}")
        pycache = os.path.join(CUSTOM_DIR, "__pycache__")
        if os.path.isdir(pycache):
            try:
                shutil.rmtree(pycache, ignore_errors=True); removed.append("__pycache__")
            except Exception:
                pass
    if moved:
        print("[OK] 已把多余脚本移入备份目录（未删除）：%s" % "、".join(moved))
        print(f"     备份位置：{os.path.relpath(backup_dir, CUSTOM_DIR)}（需要时可直接取回）")
    if removed:
        print("[OK] 已清理缓存目录：%s" % "、".join(removed))
    if not moved and not removed:
        print("[SKIP] custom/ 下无多余脚本（仅 local_customize.py 一个）")


# ---------------------------------------------------------------- 主流程
def main():
    global FORCE_MODE, AUTO_ROLLBACK
    FORCE_MODE = "--force" in sys.argv
    AUTO_ROLLBACK = "--auto-rollback" in sys.argv
    print("=" * 72)
    print("  local_customize.py —— 本地一键自定义（名称 / 图标 / 包名 / CNB / 内存）")
    print(f"  项目根目录: {REPO_ROOT}")
    if FORCE_MODE:
        print("  [模式] 强制模式 --force：跳过幂等判断，强制重写所有可修改文件")
    if AUTO_ROLLBACK:
        print("  [模式] --auto-rollback：写盘校验失败时自动还原文件，宁可不改也不破坏构建")
    print("=" * 72)

    if not os.path.isdir(REPO_ROOT):
        print(f"[ERROR] 找不到项目根目录: {REPO_ROOT}")
        sys.exit(1)

    load_config_env()
    config = CONFIG
    if not validate_core_config(config):
        print("\n[FATAL] 核心配置不合法，已在修改文件前终止。请检查 custom/config.env 或 CONFIG。")
        sys.exit(1)

    # 图标相关依赖按需准备：纯文本改写步骤（名称/包名/链接/内存参数）不依赖它。
    # 不在导入阶段安装，避免 CI/离线环境执行文本修复时被 pip 网络问题阻断。
    _ensure_icon_dependencies()

    if not os.path.isdir(CUSTOM_DIR):
        os.makedirs(CUSTOM_DIR, exist_ok=True)
        print(f"[INFO] 已创建 custom/ 目录：{CUSTOM_DIR}")

    cleanup_duplicate_scripts()

    results = []

    print("\n--- [1/12] app/build.gradle（applicationId + viewBinding）---")
    results.append(modify_build_gradle(config))

    print("\n--- [2/12] 多语言 app 名称（values / values-zh-rCN / values-zh-rTW）---")
    results.append(modify_all_strings(config))

    print("\n--- [3/12] 程序化生成整套应用图标（gen_app_icon 逻辑，风格: %s）---" % config.get("ICON_STYLE", "3d"))
    icon_ok = generate_app_icons(config)
    results.append(icon_ok)

    print("\n--- [4/12] 启动图（startup_logo / mobile_startup）---")
    results.append(replace_startup_images(config))

    print("\n--- [5/12] AndroidManifest.xml（android:label）---")
    results.append(modify_android_manifest(config))

    print("\n--- [5b/12] TV banner 接线（android:banner 指向 320x180 PNG，当贝桌面长方形）---")
    results.append(modify_manifest_banner(config))

    print("\n--- [5c/12] 默认内置壁纸（经典 wallpaper_1/2/3 置顶 + 中文名，TV:1-3-2 / 手机:1-2-3）---")
    results.append(customize_default_wallpapers(config))
    results.append(sync_mobile_wallpaper_from_tv(config))

    print("\n--- [6/12] 设置页作者链接（URL_GITHUB / URL_CNB）---")
    results.append(modify_author_links(config))

    print("\n--- [7/12] 检查更新链接（Github.java / GithubProxy.java / CI 测试）---")
    results.append(modify_update_urls(config))

    print("\n--- [8/12] 更新机制（CNB 优先 manifest + CNB 直连下载 APK + GitHub 兜底路由）---")
    results.append(modify_update_order(config))

    print("\n--- [9/12] sync-cnb-release.sh（CNB_REPO_SLUG）---")
    results.append(modify_cnb_release_script(config))

    print("\n--- [10/12] 工作流 yml（CNB 地址 + chmod +x + Gradle 缓存韧性 + sync_cnb 默认勾选 + publish_oci 默认关闭）---")
    results.append(modify_workflow_files(config))

    print("\n--- [10b/12] settings.gradle 仓库韧性（Google Maven 前置 + 429/断连后继续回退）---")
    results.append(ensure_gradle_repository_resilience(config))

    print("\n--- [11/12] gradle.properties 内存参数固化（R8 OOM 防护，单一权威）---")
    results.append(ensure_gradle_properties(config))

    print("\n--- [12/12] 最终校验：namespace / applicationId / 发布签名一致性 ---")
    ns_ok = True
    ns_pattern = re.compile(r'namespace\s*=\s*[\'"]com\.fongmi\.android\.tv[\'"]')
    for path in [os.path.join(REPO_ROOT, "app", "build.gradle"),
                 os.path.join(REPO_ROOT, "app", "build.gradle.kts")]:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                txt = f.read()
            if not ns_pattern.search(txt):
                print(f"[ERROR] {os.path.basename(path)} 中未发现 namespace com.fongmi.android.tv，请检查！")
                ns_ok = False
            else:
                print(f"[OK] {os.path.basename(path)} namespace 保持 com.fongmi.android.tv")
    results.append(ns_ok)

    # —— 应用标识一致性：applicationId 必须固定，跨版本不变才能覆盖安装 ——
    pkg = str(config.get("PACKAGE_NAME", "")).strip()
    pkg_ok = True
    if pkg:
        for path in [os.path.join(REPO_ROOT, "app", "build.gradle"),
                     os.path.join(REPO_ROOT, "app", "build.gradle.kts")]:
            if os.path.exists(path):
                with open(path, "r", encoding="utf-8") as f:
                    txt = f.read()
                if re.search(r'applicationId(?:\s*=)?\s*["\']' + re.escape(pkg) + r'["\']', txt):
                    print(f"[OK] {os.path.basename(path)} applicationId 固定为 {pkg}")
                else:
                    print(f"[ERROR] {os.path.basename(path)} applicationId 不是 {pkg}，会导致无法覆盖安装！")
                    pkg_ok = False
    results.append(pkg_ok)

    # —— 发布签名一致性：workflow 必须存在「无 keystore 即失败」的硬校验，
    #    确保所有 release APK 都用同一把 release 密钥签名，杜绝 debug 签名混入 ——
    wf_rel = os.path.join(REPO_ROOT, ".github", "workflows", "android-release.yml")
    sign_ok = True
    if os.path.exists(wf_rel):
        with open(wf_rel, "r", encoding="utf-8") as f:
            wf_txt = f.read()
        if "RELEASE_KEYSTORE_BASE64" in wf_txt and "Release signing not configured" in wf_txt:
            print("[OK] android-release.yml 含发布签名硬校验：缺少 keystore secret 时构建直接失败，"
                  "不会产出 debug 签名 APK")
        else:
            print("[WARN] android-release.yml 未发现完整的发布签名硬校验，请确认 release 始终用同一 keystore")
            sign_ok = False
    results.append(sign_ok)

    ci_cache_ok = True
    if os.path.exists(wf_rel):
        with open(wf_rel, "r", encoding="utf-8") as f:
            ci_txt = f.read()
        if "cache: gradle" in ci_txt and "Clear stale Gradle module cache" not in ci_txt:
            print("[ERROR] android-release.yml 缺少 stale Gradle module cache 清理步骤")
            ci_cache_ok = False
            _fail("android-release.yml 缺少 Gradle module cache 清理步骤")
        else:
            print("[OK] android-release.yml Gradle 缓存韧性校验通过")
    results.append(ci_cache_ok)

    gradle_settings_ok = True
    settings_path = os.path.join(REPO_ROOT, "settings.gradle")
    if os.path.exists(settings_path):
        with open(settings_path, "r", encoding="utf-8") as f:
            settings_txt = f.read()
        settings_errors = validate_gradle_repository_settings(settings_txt)
        if settings_errors:
            gradle_settings_ok = False
            for error in settings_errors:
                print(f"[ERROR] settings.gradle: {error}")
            _fail("settings.gradle 仓库韧性最终校验失败")
        else:
            print("[OK] settings.gradle Google Maven/仓库回退最终校验通过")
    results.append(gradle_settings_ok)

    # 任何一步「真失败」都必须以非零码退出，阻断提交与 CI 打包：
    #   · 图标生成失败 / 一致性校验未通过
    #   · Java 写回校验不过、YAML 被破坏、XML 解析失败等已登记进 FAILURES 的问题
    if not icon_ok or FAILURES:
        print("\n" + "=" * 72)
        if not icon_ok:
            print("  [ERROR] 图标生成失败或一致性校验未通过（实际图标与预览不一致）。")
        if FAILURES:
            print(f"  [ERROR] 共 {len(FAILURES)} 项处理失败：")
            for _msg in FAILURES:
                print(f"    · {_msg}")
        print("  本次运行以非零码退出，请勿提交；请按上方 [ERROR]/[verify] 的 FAIL 项排查后重跑。")
        print("=" * 72)
        sys.exit(1)

    print("\n" + "=" * 72)
    if all([ns_ok, pkg_ok, sign_ok, ci_cache_ok, gradle_settings_ok]):
        print("  [DONE] 自定义修改完成，且包名/namespace/签名/CI缓存/Gradle仓库一致性校验通过。")
    elif any(results):
        print("  [DONE] 自定义修改完成，但上方存在 [ERROR]/[WARN] 项，请按提示处理。")
    else:
        print("  [DONE] 未发现需要修改的内容（或所有文件已是目标状态）。")
    print("=" * 72)
    print()
    print("【签名 / 覆盖安装一致性要点（务必遵守）】")
    if pkg:
        print(f"  · 安装包名 applicationId 已固定为 {pkg}，以后每次都用本脚本生成，勿手改。")
    print("  · GitHub Secrets 里的 RELEASE_KEYSTORE_BASE64 / RELEASE_KEY_ALIAS /")
    print("    RELEASE_STORE_PASSWORD / RELEASE_KEY_PASSWORD 必须始终是【同一把】密钥，")
    print("    一旦更换 keystore，新 APK 签名变化，老用户将无法覆盖安装（需先卸载）。")
    print("  · 若设备上曾装过其它包名（如 com.silent.android.webhtv）或 debug 签名包，")
    print("    属于不同应用，需先卸载旧版再安装；之后同包名同签名即可正常增量升级。")
    print()
    print("【下一步】")
    print("  1. git add -A")
    print("  2. git commit -m \"local customize: app name/icon/package/cnb + release fix\"")
    print("  3. git push 到你的构建仓库（如 tj 的 main 分支）")
    print("  4. 在 GitHub Actions 手动触发 Android Release；sync_cnb 默认已勾选，会打包并同步 CNB，需要时再取消。")


if __name__ == "__main__":
    # --verify：仅校验已写入图标是否与预览/渲染来源一致，不修改项目（一致退出0，否则1）
    if "--verify" in sys.argv:
        load_config_env()
        _ensure_numpy()
        _ok, _ = verify_icons(CONFIG.get("ICON_STYLE", "cat"), verbose=True)
        sys.exit(0 if _ok else 1)
    # --export：仅导出全部图标到 build/icon-export/（手机版/电视版分文件夹），不修改项目
    elif "--export" in sys.argv:
        load_config_env()
        _ensure_numpy()
        do_export(CONFIG.get("ICON_STYLE", "cat"))
    else:
        main()