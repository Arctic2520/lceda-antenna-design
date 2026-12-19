# 射频全波模型

assets/patch.json 采用中心放置矩形贴片，X 方向 length_mm 为谐振边，Y 方向 width_mm。feed_x_mm 相对中心偏置，Y=0。介质板宽高为 board_mm，ground_margin_mm 是底面铜到板边的距离。height_mm 是介质厚度，er 为相对介电常数，tan_delta 按目标频率换算为等效电导率。材料值须用目标频率下厂商数据。示例为假设，不能代表所有 FR4。

- target_mhz 和 band_mhz 分别设中心与验收频段。span_fraction 是对称半扫宽比例。在 401 个宽带采样点之外，合并目标频点和含两端的 81 个带内采样点，自动去重。port_ohm 是参考阻抗。scan 支持 length_mm、width_mm、feed_x_mm。检查最差 S11 和全频带而非单一谷值，必要时用插值或加密采样核实边界。
- mesh 是最高激励频率自由空间波长对应的网格数，z_cells 是基板厚度分层数。模型为空气盒、MUR 边界、PEC 贴片与地、正交集总端口。复跑选中的 input.json，提高 mesh 与 z_cells，检查谐振、匹配和方向性变化。对高介电常数、端口或细节需另加局部网格，复核边界距离、吸收条件和 solver 日志能量衰减。单次结果不能证明收敛。
- far_field 打开时，pattern.csv 为目标频率的两个归一化主切面，directivity_dBi 表示方向性。增益与效率需要功率平衡、真实导体损耗与馈电结构。对比 [openEMS 官方教程](https://docs.openems.de/en/latest/python/openEMS/Tutorials/Simple_Patch_Antenna.html)。
- 实际射频设计应包括连接器、信号/地过孔、避空、馈线、匹配、回流地、邻近电池与壳体。倒 F、蛇形等拓扑改用 [平面模型](planar.md)，不要沿用贴片端口。验证时在馈点参考面校准 VNA，做整机状态扫频及辐射测试。
