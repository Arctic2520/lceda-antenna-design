# 线圈路径与计算

- 先区分无源标签、读卡器及无线供电。内置模型只对单条开口线圈提取阻抗。FM11NT082C 示例的 50 pF 为[数据手册](https://www.yatelian.com/uploads/20230712/a98ffd6c5921fa32ee5c7a537b5bf7a7.pdf#page=10)典型值。别把它套到其他芯片。参考 [ST AN2866](https://www.st.com/resource/en/application_note/an2866-guidelines-for-mounting-surface-mount-packages-stmicroelectronics.pdf) 了解调谐与测量方法，最终目标以器件及应用要求为准。
- assets/nfc.json 为顶层直角矩形螺旋。board_mm 为板宽、高，margin_mm 从板边到铜边，gap_mm 为铜间净距。端点保持开放以便接器件。高度按导体中心平面间距近似，铜厚另设。scan 可组合 turns、trace_mm、gap_mm、margin_mm、added_pf。间距、过孔和板边余量另按板厂与整板规则检查。
- 频率单位 MHz。chip_pf、added_pf 和 stray_pf 每个场景相加作为并联总电容。取 L = Im(Z)/(2πf)，LC 谐振只是定电感、一阶估算。stray_pf 是人为假设，需做灵敏度分析。不支持自动提取分布电容、涡流屏蔽、非线性取电或估算读距。若所需总电容低于已有总电容，增加并联电容只会继续降频。
- meshes 是截面宽度和厚度方向的丝数。比较最后两档 L、R 的相对变化，未收敛要分别标明。不要用未收敛的 R 算可信 Q。限制单次密集求解规模，先粗筛后精算。转角、电流回路、附近金属和过孔等效截面也有误差。绕组电感以实测校准，装芯片后再用弱耦合环扫频并测试手机读写与实际负载。

## 读取已画好的线圈

assets/extract.json 是 演示输入字段的虚拟板，不能直接用于其他 Gerber。修改新配置的 terminals 两端 [x,y,层号]、via_centers_mm 过孔中心和尺寸、芯片与板参数。坐标相对 Gerber 原点，Y 向下。顶层 1、底层 2。

```powershell
& $py -B "$sk/scripts/gerber.py" ./original.zip ./extract.json ./path.json
& $py -B "$sk/scripts/antenna.py" ./path.json ./replay
```

只支持嘉立创 Pro 公制 4.5 位绝对坐标、圆光圈直线 Track、已指定的通孔和无分支路径。检查 GBL/GTL、钻孔文件、各拐点与焊盘归属，确认没有额外弧线、相交、缺失过孔或铺铜短路。解析器仅按坐标端点连图，不能判定整板连通性。遇到其他格式从 EDA 回读真实铜层，手动构造 path_mm（连续 [x,y,z]，顶层 0，底层负板厚）和 widths_mm（每段一个宽度，竖直段用等效实心方柱边长）。已有路径仅能扫 added_pf。独立回画会用小测试焊盘替代原器件，禁止替换原工程。
