"""未匹配到路由时展示的 404 页面"""

NOT_FOUND_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>404 - 页面不存在</title>
  <style>
    * { margin: 0; padding: 0; box-sizing: border-box; }
    body {
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC",
                   "Microsoft YaHei", sans-serif;
      background: #f5f7fa;
      color: #303133;
    }
    .card { text-align: center; padding: 24px; }
    .code {
      font-size: 120px;
      font-weight: 700;
      line-height: 1;
      color: #409eff;
      letter-spacing: 4px;
    }
    .title { margin-top: 16px; font-size: 22px; font-weight: 600; }
    .desc { margin-top: 8px; font-size: 14px; color: #909399; }
  </style>
</head>
<body>
  <div class="card">
    <div class="code">404</div>
    <div class="title">页面走丢了</div>
    <div class="desc">你访问的地址不存在，或已被移走。</div>
  </div>
</body>
</html>
"""
