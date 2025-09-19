# 项目介绍
本项目源自于[Autorun](https://github.com/cwlm/SJTU_AutoRun)，该项目实现了自动刷校园跑，但是没有修改系统时间实现多次跑步的功能，经过修改后无需多次操作，便可直接一次性刷完80km任务

```
注：校园跑系统有以下隐藏规则
1. 交我办客户端的校园跑功能会在结束跑步后产生跑步记录，其中包含时间和距离等信息。
2. 交我办会在生成跑步记录后自动尝试上传，当跑步记录的日期在当前时间之前，则可以上传成功，不满足则上传失败，任何在当前日期之前的记录都可以上传。
3. 上传失败的记录可以手动上传

因此，推荐在学期的中后期，运行此程序，从而一次完成校园跑任务。
```

# 使用方法
## 环境准备
本项目基于autorun项目，需要在电脑中下载雷电模拟器9，并配置交我办：
- 安装 [雷电模拟器9](https://www.ldmnq.com/)
- 在其中安装 `交我办3.4.3`(安装包在项目文件里有，可以复制到C:\Users\username\Documents\leidian9\Pictures\目录下（username改成自己的），然后在模拟器里的`雷电游戏中心-右上角下载按钮-apk管理`里找到并安装)
- 登录Jaccount

python环境：
- [安装 Python](https://zhuanlan.zhihu.com/p/111168324) , 推荐安装 [Python3.11](https://www.python.org/downloads/release/python-3119/).
- 如果已经有python，可以跳过上一步操作，如果已经有conda，可以自行配置相应环境，后续不做赘述
- 在命令行中输入以下内容安装项目包：
```sh
pip install -U sjtuautorun
```
## 运行
需要修改`settime.py`文件里的lddir变量，将其改为雷电模拟器9的安装目录。

然后在命令行中执行以下步骤，直接运行main.py即可：
```sh
cd /project_path/ # /project_path/ 将/project_path/改为本项目的目录
```
然后输入
```sh
python main.py
```
运行程序即可

## 个性化运行
考虑到可能有跑了一部分的情况，可以打开`交我办-智慧体育-运动健康-跑步记录-跑步记录`查看自己没有跑的周数，在`calculate_dates.py`文件里修改最上面runweeks数组的周数（记得周数要-1，例如我只需要跑第1，2周就改成[0,1]），然后运行即可
