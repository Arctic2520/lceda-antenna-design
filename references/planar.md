# 六种平面天线与星闪 SLE

## 如何选型

| 模型 | 适合先试的场景 | 直流关系 | 主要调整项 |
|---|---|---|---|
| ifa 倒 F | 板边有连续空区，单端馈电 | 短路臂接地 | short_mm、feed_mm、tail_mm、clearance_mm |
| mifa 蛇形倒 F | 沿板边的可用长度较短 | 短路臂接地 | 同上，再调 folds、pitch_mm、depth_mm |
| meander 蛇形单极子 | 需要开路末端，无直流短路臂 | 辐射臂与地隔离 | 折数、间距、折深、尾长 |
| inverted_l 倒 L | 需要把直臂折到板边 | 辐射臂与地隔离 | clearance_mm、feed_mm、tail_mm |
| monopole 直单极子 | 有纵向空间，可用来做初始对照 | 辐射臂与地隔离 | clearance_mm、feed_mm |
| dipole 平衡偶极子 | 独立对称基板，可提供差分馈电 | 两臂隔离 | arm_mm、gap_mm |

星闪、Wi-Fi 和蓝牙描述应用与频段。先核对芯片射频参考电路、目标信道、带宽、端口形式、板材、禁布区、地平面与外壳。不要把平衡偶极子一端直接改成整板地。按实际系统增加巴伦或共模抑制结构。

[海思 WS63 产品资料](https://www.hisilicon.com/cn/products/connectivity/short-range-iot/wifi-nearlink-ble/ws63)列出 SLE 1.0 和 2.4 GHz Wi-Fi。[海思星闪射频测试文档](https://docs.hisilicon.com/projects/hs-fbb/master/HiDiTingV100/others/%E8%93%9D%E7%89%99%E6%98%9F%E9%97%AA%E5%B0%84%E9%A2%91%E6%B5%8B%E8%AF%95%E6%8C%87%E5%8D%97/%E6%B5%8B%E8%AF%95%E5%87%86%E5%A4%87%E4%B8%8E%E5%B0%84%E9%A2%91%E6%8C%87%E4%BB%A4.html)列出了 SLE 0 至 78 信道中心频率。nearlink_sle.json 以 2402、2441、2480 MHz 为低中高检查点，对 2402–2480 MHz 连续扫频。该范围用于示范信道中心覆盖，不代表所有信道占用带宽或合规测试要求。若需整段 2400–2483.5 MHz，应显式修改 band_mhz 后复跑。50 Ω 是天线端参考，不能由此推定芯片引脚阻抗。参考 [TI AN058](https://www.ti.com/lit/an/swra161b/swra161b.pdf) 了解地平面对调谐的影响。

## 几何约定

所有长度使用 mm，板左上角为原点，右为正 X，下为正 Y。模型是顶层理想导体和板材，底层无铜。以实际板的接地和叠层为准。加底层整面地会改变模型，不能沿用结果。

- board_mm 给出宽和高，height_mm 为基材厚度。margin_mm 为铜到板边的最小余量，trace_mm 为线宽。gap_mm 是馈电间隙，端口跨过间隙，测试焊盘位于已有铜内。
- 除偶极子外，clearance_mm 为地上边缘的 Y 坐标，top_mm 为辐射臂顶边 Y，feed_mm 和 short_mm 为馈电臂和短路臂左边缘的 X 坐标。两个坐标都按板原点计算。倒 F 端子经短路臂直流相通，独立样板将两端标为 GND 以表达铜的连通性。整板接入必须核对直流隔离、匹配和网络边界，禁止把芯片 RF 网直接重命名为 GND。
- tail_mm 从馈电臂或最后一道折回臂右边缘算起。folds 为完整下折再上折的次数，pitch_mm 是相邻竖臂的中心距，depth_mm 是上下横臂的中心距。平衡偶极子以板中心为馈点，arm_mm 为单臂长度。
- 可在 scan 中组合上表调整项及 trace_mm、gap_mm，允许项见 scripts/planar.py 中的 SCAN。先跑一组，判断频率偏移后再调整。脚本保留每组独立数据，最多 64 组。边界不合适时调整扫频范围。不要通过减小地平面或强制改变净空来迎合数值。
- 写入 EDA 时，边界完全位于相邻同网矩形内的铜块会向内搭接不超过 0.03 mm，避免 mil 舍入断连。求解和绘图的铜并集应相同。检查端子、回流路径、地边、端口间隙和禁布区。该机制只适用于内置矩形结构。

## 仿真与验收

1. 运行 scripts/antenna.py。mesh 控制空气中的最大步长，z_cells 控制板厚方向分层，subdivisions 控制窄导体和馈电间隙的分段。三者都要做敏感性检查。默认 MUR 空气边界距板边约 0.45 个目标波长，可用 air_wavelengths 调整。验证重要结果时扩大空气盒或另建 PML 模型。
2. 先看最差频点和目标输入阻抗，再比较带宽、方向性和可实现尺寸。sweep.csv 包含扫频与阻抗，antenna.s1p 可导入射频工具。far_field 为 true 时记录目标频率的两条方向图切面。方向性不含真实馈线、导体损耗、失配与装配影响，不能当成实测增益。
3. 正式方案按实际 PCB 复建地、走线、匹配元件、外壳和电池。对比 VNA 去嵌入测量、低中高频点通信测试及整机辐射测试。独立样板只用于几何与模型评审。
