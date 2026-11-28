# 末影接口

面向网易《我的世界》基岩版 ModSDK 的末影接口模组。0.4.5 包含三种材料、物品导管、逐面配置界面和基础物品搬运。玩家可见的名称和界面文本使用简体中文。

## 移植基准

以 [Ender IO 8.2.14-beta（NeoForge 1.21.1）](https://modrinth.com/mod/enderio/version/dwJgjnxp) 的发行包为准。新增或修改物品时，逐项核对发行包简中语言文件中的名称、模型实际引用的贴图，以及配方中的材料 ID 和产出数量。网易版的适配差异在对应改动中说明。

默认优先使用上游现成的模型、贴图、动画、音效和简中名称。网易版需要适配时，按上游资源转换坐标、UV、动画帧和渲染配置，并记录来源及适配差异。只有项目维护者明确要求时，才重画贴图或重新设计外观。发布前分别对照放置、连接、手持和背包效果。

本地参考源码位于项目同级目录 `../Ender IO upstream 1.21.1/`，来自上游 `1.21.1` 分支的[固定提交](https://github.com/Team-EnderIO/EnderIO/commit/befd71596adaa091ce4762b6e446629f211ededd)。Java 代码和手写资源分别在 `enderio/src/main/java/` 和 `enderio/src/main/resources/`，生成的模型与配方在 `enderio/src/generated/resources/`。核对发行版差异时，以对应版本实际随包发布的文件为准。

物品导管沿用上游 `conduit_core.json`、`conduit_connection.json`、`textures/block/conduit/item.png` 和同名动画配置。静态底图取原动画第一帧。世界模型中的六向连接臂分别使用各自方向的坐标和逐面 UV。独立物品栏模型用 `minecraft:item_visual` 加载上游 12 单位立方体及其原贴图，缩放已在独立测试包中确认。

0.2.5 的实机色标显示，四个水平连接臂的顶面把原贴图的 V 起点放到了两臂中缝。0.2.6 仅在这四个面用负 V 范围翻转取样，让贴图深边回到管芯端。回归时检查东西、南北直线的顶面中缝。

方块状态记录六个方向的管间连接，共 64 种。端板和箭头来自上游 `conduit_connector.json`、`conduit_connection_box.json` 和 `models/block/io/` 下的模型。接头各面的贴图由原版像素合成并预旋转，单层表面同时显示底色和箭头。客户端按已加载的区块同步端口状态。若模型还未就绪，会缓存状态并在模型加载时重新设置 Molang。端板模型按网易方块实体的原点转换，点击范围从转换后的几何生成。端口的短接臂沿用上游第一帧贴图，原生管身使用翻页动画。

重新生成端口资源时，在项目目录运行以下命令。

```powershell
$upstream = (Resolve-Path '../Ender IO upstream 1.21.1/enderio/src/main/resources/assets/enderio').Path
python tools/convert_port_models.py $upstream
./tools/build_port_atlas.ps1 -Upstream $upstream -Resources (Resolve-Path resource_pack_enderio).Path
```

## 文件结构

```text
behavior_pack_enderio/
  EnderIOScripts/
    modMain.py             ModSDK 模组入口
    server.py              服务端事件、连接显示和搬运周期
    port_menu.py           服务端端口会话和配置提交
    client.py              客户端界面注册和状态同步
    port_display.py        客户端端口渲染和点击处理
    port_screen.py         存入、提取控件
    conduits/
      bundle.py            导管束的存档格式和默认部件
      ports.py             六面配置及相邻端口定位
      port_views.py        按区块同步端口外观
      picking.py           根据端口几何进行射线点选
      item_transfer.py     连通分量、物品结算和退回记录
  netease_blocks/          方块及其组件
  netease_items_beh/       物品行为
  netease_recipes/         合成和烧制配方
resource_pack_enderio/
  blocks.json              方块外观与声音
  models/blocks/           基岩版方块几何和独立 3D 物品模型
  ui/                      导管端口配置界面
  netease_items_res/       物品显示属性
  textures/                物品、方块和对应图集
  texts/                   简中显示文本
```

导管束方块使用稳定 ID `enderio:conduit_bundle`。当前用它的原生方块物品完成放置和回收，游戏内显示为“物品导管”。放置时方块实体创建版本为 1 的导管束数据，初始包含 `enderio:item` 部件。以后同格安装其他导管时，继续在这份导管束数据中记录部件和逐面配置。

## 在 MC Studio 中测试

将 `behavior_pack_enderio/` 和 `resource_pack_enderio/` 放在导入 ZIP 的根目录。打包前在行为包中创建空的 `entities/` 目录，并确认 ZIP 保留 `behavior_pack_enderio/entities/` 目录条目。将两套包加载到同一个测试世界。

在同一测试世界启用工业模组通用前置库 IML 0.1.5。导管通过 API v1 查询相邻方块接触面的 `item` 能力。箱子、木桶、潜影盒和其他通过 IML 注册的物品端口都走这套查询。搬运会重新取得各面的实际端口，按源库存每秒最多搬运 32 个物品。

新版 ZIP 通过本地检查后，清理项目目录里的旧版验收 ZIP。

在项目目录运行 `python -B -m unittest discover -s tests`，可以检查六向连接状态、区块重载以及世界模型与碰撞盒的对应关系。

使用以下命令获取物品，或在工作台和熔炉中验证配方。

```mcfunction
/give @s enderio:binder_composite
/give @s enderio:conduit_binder
/give @s enderio:pulsating_iron_nugget
/give @s enderio:conduit_bundle
```

1. 摆「木桶 → 三段物品导管 → 潜影盒」。容器和导管的方块格需要共用一个面。两侧端口默认开启「提取」、关闭「存入」。先看端板是否贴近容器、短接臂是否和管芯对齐。
2. 空手从斜侧点端板上缘、角落和接头，确认打开的是正确一侧的设置。源端只开启「提取」，目标端只开启「存入」。在木桶放入 10 个苹果，待下一搬运周期，核对木桶减少 10 个、潜影盒增加 10 个。点容器的其他面确认仍可打开容器界面。
3. 同时开启同一侧的「存入」和「提取」，确认连接头显示双向箭头。同时关闭后，确认该侧端板、接头和朝箱子的管臂都收起。要重新配置隐藏端口，空手右键管芯靠箱子的那一侧。
4. 保存重进，确认端板外观和逐面配置恢复。检查导管与导管的六向连接、原有碰撞和立体物品栏模型。启动日志应显示导管注册成功且只有 64 种方块状态。
