项目内置 PDF 导出中文字体目录。

当前导出逻辑会优先读取本目录下的字体文件，其次才回退到服务器系统字体。

当前已内置并优先读取的字体文件名：

- `wqy-microhei.ttc`
- `wqy-zenhei.ttc`
- `NotoSansCJK-Regular.ttc`
- `NotoSansCJKsc-Regular.otf`

部署迁移时请保留本目录中的中文字体文件，避免目标服务器缺少系统中文字体时导致 PDF 导出失败。
