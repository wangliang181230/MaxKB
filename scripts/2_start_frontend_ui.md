# 1、进入UI目录
```shell
cd ../ui
```

# 2、启动前端UI Web（管理端 admin SPA，端口 3000）
```shell
npm run dev
```

# 3、准备就绪，在浏览器端打开MaxKB
http://127.0.0.1:3000/admin/application

# 4、再开一个终端，启动对话端 chat SPA（端口 3001）
说明：管理端列表页点击“去对话”时，开发模式下会固定打开 http://127.0.0.1:3001/chat/<access_token>，
该页面由独立的 chat SPA 提供，不启动它会报“暂时无法访问服务”。
```shell
npm run chat
```
