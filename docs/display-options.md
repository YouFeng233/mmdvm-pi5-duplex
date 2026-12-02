# 屏幕连接方案

同一镜像准备 HDMI 和 DSI 两种常用连接方式。保留官方 `vc4-kms-v3d`、`display_auto_detect=1`、桌面显示设置和 Squeekboard 触摸键盘，不固定某块屏幕的分辨率，也不加入未经确认的第三方屏幕 overlay。

| 连接方式 | 准备方式 | 说明 |
| --- | --- | --- |
| micro-HDMI 转 HDMI | 通过显示器 EDID 自动识别分辨率；桌面和本地面板全屏 | 七英寸 HDMI 屏同样适用；实际供电按屏幕规格 |
| HDMI 显示 + USB 触摸 | HDMI 提供图像，USB HID 提供触摸输入 | USB 线用于触摸时，不代表图像也通过 USB 传输 |
| 官方第一代七英寸 DSI 触摸屏 | 保留官方自动识别，原生 800×480 | Pi 5 的排线尺寸与旧款树莓派不同，需要合适的 22 转 15 针显示排线 |
| 官方 Touch Display 2 七英寸 DSI 触摸屏 | 保留官方自动识别与触摸键盘，原生 720×1280 | 可在桌面显示设置中转为横屏 1280×720 |
| 第三方 DSI 屏 | 使用官方 KMS 显示框架，按具体型号补充厂家要求的 overlay | DSI 接口本身不能保证任意面板自动识别 |
| SPI / GPIO 屏 | 预留型号适配，暂不启用通用驱动 | 需核对控制器、Pi 5 / Wayland 支持及与 MMDVM/PoE HAT 的引脚冲突 |

## 方向与触摸

使用桌面的 Preferences → Control Centre → Screens 选择目标屏幕及方向。显示旋转和触摸实际位置需要一起检查。桌面环境不套用仅改变文字控制台的 `video=...,rotate=...` 来代替桌面旋转。

如果同时连接多个屏幕，可在桌面设置中选择排列、主屏和方向。默认不关闭其他接口，不强制 DSI 或 HDMI 优先。

## 已做的软件检查

浏览器分别检查了 800×480、1024×600、720×1280、1280×720：没有整页横向或纵向溢出；双时隙 Caller 卡显示呼号、DMR ID、姓名和国家。最近 20 次通话位于可滚动表格中，较窄屏幕可横向查看右侧质量指标。

这些是界面尺寸检查。图像输出、实际触摸坐标、亮度和接线仍需对应屏幕的实机检查。

## 官方参考

- 第一代屏幕：https://www.raspberrypi.com/documentation/accessories/display.html
- Touch Display 2：https://www.raspberrypi.com/documentation/accessories/touch-display-2.html
- 桌面显示设置：https://www.raspberrypi.com/documentation/computers/configuration.html