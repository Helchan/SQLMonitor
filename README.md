# SQLMonitor

监听 JetBrains IDEA SQL 日志并还原可执行 SQL。运行环境为 Python 3.12，仅使用标准库。

## 性能机制

输出读取、解析和显示相互解耦；队列使用背压避免突发输出时静默丢日志；UI 按时间片批量插入带语法标签的文本，持续输出时仍可响应选择、滚动和搜索；历史记录按已记录的行跨度一次性裁剪，不扫描全文。极端长的单条日志按 1024 字符的内部显示块渲染，复制时自动移除显示分块换行，不改变复制内容。

搜索先处理当前可视区域，再向后分片扫描并从顶部回绕；每个 UI 时间片限制扫描行数和新增高亮数，高频短词最多保留 10000 个高亮，避免一次全文搜索或海量标签阻塞鼠标与滚动。调度、滚轮归一化、复制和水平滚动均使用 Python/Tk 跨平台接口，兼容 Windows、macOS 与 X11；主要使用场景按 Windows 的 120 倍数滚轮增量处理。

## 验证

```bash
python3.12 -m unittest discover -s tests -p 'test_*.py' -v
python3.12 tests/benchmark_console.py --records 10000 --mebibytes 50
python3.12 tests/benchmark_console.py --records 10000 --mebibytes 50 --limit 100
python3.12 tests/benchmark_console.py --records 10000 --mebibytes 50 --search x
```

性能基准会使用真实 Tk 文本控件打印 10000 条、至少 50 MiB 文本并在输出期间启用搜索；UI 心跳停顿超过 100ms、记录丢失、环形边界错误或内容不完整时基准失败。50 MiB 是验收线，并非硬容量上限。

当前版本：v1.0.17
