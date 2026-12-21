# CodeYun · B 站视频字幕扩展

## 安装

1. 保持 CodeYun 前端运行，例如 `http://localhost:5173`。
2. 打开 `chrome://extensions`，开启开发者模式。
3. 点击“加载已解压的扩展程序”，选择本目录。
4. 打开任意 `https://www.bilibili.com/video/BV...` 视频页，右侧会出现字幕面板。

首次打开未收录的视频时，面板会提供“导入并生成字幕”按钮。字幕数据仍保存在 CodeYun 中，按 CodeYun 当前登录账号隔离。

## 更新

面板页面由 CodeYun 直接提供，字幕功能更新只需刷新 CodeYun 前端。只有修改本目录的 `manifest.json` 或 `content.js` 时，才需要在 `chrome://extensions` 中点击一次扩展刷新按钮。

## 设置

点击浏览器工具栏的扩展图标可以修改 CodeYun 地址（默认 `http://localhost:5173`），并切换当前视频页的字幕面板显示状态。
