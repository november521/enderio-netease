# 末影接口

面向网易《我的世界》基岩版 ModSDK 的末影接口模组。包含三种材料、物品导管、双栏端口界面、存入和提取频道、优先级、轮送和自供给。玩家可见的名称和界面文本使用简体中文。

## 移植基准

以 [Ender IO 8.2.14-beta（NeoForge 1.21.1）](https://modrinth.com/mod/enderio/version/dwJgjnxp) 的发行包为准。新增或修改物品时，逐项核对发行包简中语言文件中的名称、模型实际引用的贴图，以及配方中的材料 ID 和产出数量。网易版的适配差异在对应改动中说明。

默认优先使用上游现成的模型、贴图、动画、音效和简中名称。网易版需要适配时，按上游资源转换坐标、UV、动画帧和渲染配置，并记录来源及适配差异。只有项目维护者明确要求时，才重画贴图或重新设计外观。发布前分别对照放置、连接、手持和背包效果。

本地参考源码位于项目同级目录 `../Ender IO upstream 1.21.1/`，来自上游 `1.21.1` 分支的[固定提交](https://github.com/Team-EnderIO/EnderIO/commit/befd71596adaa091ce4762b6e446629f211ededd)。Java 代码和手写资源分别在 `enderio/src/main/java/` 和 `enderio/src/main/resources/`，生成的模型与配方在 `enderio/src/generated/resources/`。核对发行版差异时，以对应版本实际随包发布的文件为准。

物品导管沿用上游 `conduit_core.json`、`conduit_connection.json`、`textures/block/conduit/item.png` 和同名动画配置。静态底图取原动画第一帧。世界模型中的六向连接臂分别使用各自方向的坐标和逐面 UV。独立物品栏模型用 `minecraft:item_visual` 加载上游 12 单位立方体及其原贴图，缩放已在独立测试包中确认。

0.2.5 的实机色标显示，四个水平连接臂的顶面把原贴图的 V 起点放到了两臂中缝。0.2.6 仅在这四个面用负 V 范围翻转取样，让贴图深边回到管芯端。回归时检查东西、南北直线的顶面中缝。

从 0.4.12 起，导管只有一个默认方块状态。`netease:connection` 检查同类导管，管身模型、选框和碰撞统一按 `query.is_connect` 显示六向管臂。物品网络仍从已加载区块的实际导管位置查找邻居。

端板和箭头来自上游 `conduit_connector.json`、`conduit_connection_box.json` 和 `models/block/io/` 下的模型。箭头分别使用存入和提取频道的染料颜色，按上游 UV 预旋转，渲染面与接头表面相距约 0.04 模型单位。客户端按已加载区块同步开关和颜色，模型就绪后写入 Molang。端板模型按网易方块实体的原点转换，点击范围从转换后的几何生成。端口的短接臂沿用上游第一帧贴图，管身继续引用翻页动画图集条目。

0.4.10 优先在每个带可见端板的导管格上创建一个纯客户端实体，模型由同一套端板几何转换到实体原点，裁剪交给客户端实体渲染器。端口关闭、区块卸载或切换维度后清理对应实体。客户端实体或 Molang 节点初始化失败时使用方块实体渲染。日志中的 `client actor ready` 和 `block renderer ready` 可以区分两条渲染路径。

0.4.11 将端板客户端实体的生成偏航角设为 180°，让整套模型的水平朝向与导管方块的坐标对齐。

端口界面坐标来自上游 `ConduitScreen`、`IOConduitScreenType`、`ItemConduitScreenType` 和 `ConduitSelectionButton`。使用原版 206×195 面板、导管页签、存入和提取频道图标、勾选图标、红石模式和轮送、自供给图标。按钮边框按 `EnderButton` 引用的 Java 版控件贴图九切。点击优先级数字可循环切换 1、10 或 100 的步长。红石、过滤器和背包槽位先按原版显示，点击时无操作。

重新生成端口资源时，在项目目录运行以下命令。

```powershell
$upstream = (Resolve-Path '../Ender IO upstream 1.21.1/enderio/src/main/resources/assets/enderio').Path
python tools/convert_port_models.py $upstream
./tools/build_port_atlas.ps1 -Upstream $upstream -Resources (Resolve-Path resource_pack_enderio).Path
./tools/build_port_gui_buttons.ps1 -ClientJar '<1.21.1 客户端 JAR 路径>' -Resources (Resolve-Path resource_pack_enderio).Path
```

## 文件结构

```text
behavior_pack_enderio/
  EnderIOScripts/
    modMain.py             ModSDK 模组入口
    server.py              服务端事件、端口外观和搬运周期
    port_menu.py           服务端端口会话和配置提交
    client.py              客户端界面注册和状态同步
    port_display.py        客户端端口渲染和点击处理
    port_actors.py         端板客户端实体及其 Molang 更新
    port_screen.py         原版布局上的频道、优先级与搬运控件
    conduits/
      bundle.py            导管束的存档格式和默认部件
      item_config.py       物品端口配置、默认值和编辑校验
      ports.py             六向坐标及端口模式和定位
      port_views.py        按区块同步端口外观
      picking.py           根据端口几何进行射线点选
      item_routing.py      连通分量、频道筛选和目标排序
      item_transfer.py     物品结算、逐面轮送和退回记录
  netease_blocks/          方块及其组件
  netease_items_beh/       物品行为
  netease_recipes/         合成和烧制配方
resource_pack_enderio/
  blocks.json              方块外观与声音
  models/blocks/           基岩版方块几何和独立 3D 物品模型
  models/netease_block/    网易原生管身模型
  ui/                      导管端口配置界面
  netease_items_res/       物品显示属性
  textures/                物品、方块和对应图集
  texts/                   简中显示文本
```

导管束方块使用稳定 ID `enderio:conduit_bundle`。当前用它的原生方块物品完成放置和回收，游戏内显示为“物品导管”。放置时方块实体创建版本为 1 的导管束数据，初始包含 `enderio:item` 部件。以后同格安装其他导管时，继续在这份导管束数据中记录部件和逐面配置。

旧存档中缺省的存入与提取频道会按绿色读取，缺省的优先级按 0 读取。导管将物品从提取频道搬到同色的存入端口。存入优先级范围为 −9999 至 9999，数值越大越先尝试。同优先级先按导管路径长度、再按两容器的方块距离排序，目标空间不足时继续尝试下一个目标。

轮送和自供给在旧存档中默认关闭。轮送按排序后的同频道目标列表轮换，成功搬运后才前进，满箱跳过。轮送开关逐面保存，轮送位置在区块卸载后重置。自供给允许把物品送回同一容器的其他物理槽位，同一个搬运周期中不会再次提取刚送回的槽位。

## 在 MC Studio 中测试

将 `behavior_pack_enderio/` 和 `resource_pack_enderio/` 放在导入 ZIP 的根目录。确认 ZIP 保留 `behavior_pack_enderio/entities/` 目录条目及端板实体定义。将两套包加载到同一个测试世界。

在同一测试世界启用工业模组通用前置库 IML 0.1.5。导管通过 API v1 查询相邻方块接触面的 `item` 能力。箱子、木桶、潜影盒和其他通过 IML 注册的物品端口都走这套查询。搬运会重新取得各面的实际端口，按源库存每秒最多搬运 32 个物品。

0.4.12 单状态方案已通过网易版实机验收。导入 `EnderIO-Conduit-0.4.12.zip` 即可使用。复测存档升级时，在旧世界副本中检查已放置的导管和端口配置。

在项目目录运行 `python -B -m unittest discover -s tests`，可以检查六向网络寻路、区块重载、模型与碰撞盒的配置，以及频道、优先级和搬运结算。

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
4. 检查两段导管在六个方向连接和拆除时的模型、选框和碰撞，再检查跨区块接缝、管身翻页动画和立体物品栏模型。保存重进，确认管臂、端板和逐面配置恢复。在旧世界副本升级后重复检查，并核对内容日志里的导管注册。
5. 在同一条管网上接三个存入端口。其中两个选绿色，另一个选蓝色并设最高优先级。源端选绿色时只有绿色目标收货。把较远的绿色目标优先级调高，确认该目标先收货，填满后另一个绿色目标继续收货。把源端提取频道切到蓝色，确认蓝色目标开始收货。重进后核对两侧频道和优先级。
6. 两个绿色目标设不同优先级，源端开启轮送并分批放入物品。确认两个目标依次收货，其中一个装满后另一个继续收货。把同一端口的存入设为蓝色、提取设为红色，从上、下和侧面观察两枚箭头的颜色和方向。
7. 用靠近木桶并向上抬镜头的方式复现视野边缘问题，观察承载端板的导管格移出画面时，仍在画面内的端板是否整块消失。确认日志出现 `client actor ready`，再检查六向端板位置、双色箭头和右键界面。
8. 打开配置界面并切换频道，查看内容日志是否仍报缺少 `$pressed_button_name`。检查存入、提取、优先级、色板及返回按钮。
