# QEMU 写回缓存故障定位

这份记录解释旧的 `update-reboot-v2` 故障，不是实体 TF 卡断电测试，也不是重新认证 Preview13。公开镜像、应用签名包和现场 Pi 均未修改。

原测试在虚拟机内完成更新中断检查点后强杀 QEMU；第二次启动时更新日志 JSON 无法解析，应用 Python 模块还报告零字节。原始故障覆盖盘和母盘一直只读，检查前后覆盖盘 SHA256 不变。

## 原盘观察

使用只读 QCOW2/ext4 解析和 QEMU 自带工具交叉检查：

- 独立更新器的八个文件仍与准备好的母盘逐字节一致；其 Python 和 JSON 可以解析。
- 选取的四个应用模块，以及更新事务和测试预期等文件，总共九个文件内容全部为零；最高已提交序号文件仍有效。
- 三处异常文件的数据块映射回母盘的零区。QEMU 原生只读读取也得到零，排除了仅是 Python 文件系统解析器的误读。
- 覆盖文件的物理数据区仍有一段同结构、同长度的有效预期 JSON，其 64KiB 簇内偏移也与逻辑文件相同，但该逻辑地址没有引用它。

因此观察到的是未保留的虚拟数据映射，而不是 JSON 序列化器输出了空文本。该盘已经经过失败后的第二次启动；记录描述的是此时的持久化状态，不声称还原所有崩溃瞬间的内存状态。

见[文件检查](readonly-files.json)、[独立映射与读取](readonly-qemu-map.json)及[摘要](summary.json)。

## 独立缓存对照

在同一个 QEMU 10.0.13 块后端上新建三个小型稀疏 QCOW2，不启动来宾 OS 或更新器。在 6GiB 处写入 64KiB 固定模式，确认写入和读回完成，随后强杀 `qemu-io` 子进程，再由新进程检查数据：

| 条件 | 强杀后固定模式保留 |
| --- | --- |
| writeback，无显式后端 flush | 否，映射回零区 |
| writeback，先显式 flush | 是 |
| directsync，无额外 flush | 是 |

三种情况均先获得成功的写入和读回确认。这个对照只刻画块缓存语义，不等同于在真实硬件上调用 fsync 或切断电源。见[实际结果](cache-probe.json)和[可复查工具](../../../scripts/test-fixtures/qcow-cache-probe.py)。

当前构建的 SD 前端在 `hw/sd/sd.c` 使用 `blk_pwrite(..., 0)`，文件中没有显式 `blk_flush` 调用，见[源码指纹](qemu-source.json)。QEMU 官方文档区分了 writeback 与 directsync 的写缓存语义：[缓存选项](https://www.qemu.org/docs/master/system/invocation.html)。结合原盘映射与独立对照，这解释了为什么该模型下的来宾同步检查点不能直接视为后端缓存已经持久化。

测试启动器现在默认 `directsync`，仍允许明确选择 `DMR_QEMU_CACHE=writeback` 保留负向实验。旧的失败记录没有改成通过。此前 directsync 中断/重启检查通过，以及 Preview13 的完整正常关机检查通过，也都不能替代实际 Pi5、TF 卡及其控制器的断电验收。

## 复查方式

为 `scripts/test-fixtures/qcow-cache-probe.py` 提供空的专用 Docker 卷 `/probe`、只读源码 `/project`、`DMR_CACHE_PROBE=1`，并使用包含 `qemu-img`、`qemu-io` 和 `stdbuf` 的构建工具镜像。工具只创建三个新的合成文件，拒绝非空挂载；归档 `cache-probe.json` 后清理卷。不要把真实 TF 卡、已有磁盘或含用户数据的目录挂载到 `/probe`。

原盘解析使用独立工具目录中的 Dissect 库，版本记录在摘要中；通过其[QCOW2接口](https://docs.dissect.tools/en/latest/api/dissect/hypervisor/disk/qcow2/index.html)显式指定只读 backing 文件，没有挂载文件系统或回放日志。完整原盘仍保留供后续核查。
