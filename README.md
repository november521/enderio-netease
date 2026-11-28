# 末影接口

面向网易《我的世界》基岩版 ModSDK 的末影接口模组。当前版本包含三种材料、对应配方和空壳物品导管。玩家可见的名称和界面文本使用简体中文。

## 移植基准

以 [Ender IO 8.2.14-beta（NeoForge 1.21.1）](https://modrinth.com/mod/enderio/version/dwJgjnxp) 的发行包为准。新增或修改物品时，逐项核对发行包简中语言文件中的名称、模型实际引用的贴图，以及配方中的材料 ID 和产出数量。网易版的适配差异在对应改动中说明。

默认优先使用上游现成的模型、贴图、动画、音效和简中名称。网易版需要适配时，按上游资源转换坐标、UV、动画帧和渲染配置，并记录来源及适配差异。只有项目维护者明确要求时，才重画贴图或重新设计外观。发布前分别对照放置、连接、手持和背包效果。

本地参考源码位于项目同级目录 `../Ender IO upstream 1.21.1/`，来自上游 `1.21.1` 分支的[固定提交](https://github.com/Team-EnderIO/EnderIO/commit/befd71596adaa091ce4762b6e446629f211ededd)。Java 代码和手写资源分别在 `enderio/src/main/java/` 和 `enderio/src/main/resources/`，生成的模型与配方在 `enderio/src/generated/resources/`。核对发行版差异时，以对应版本实际随包发布的文件为准。

物品导管沿用上游 `conduit_core.json`、`conduit_connection.json`、`textures/block/conduit/item.png` 和同名动画配置。静态底图取原动画第一帧。世界模型中的六向连接臂分别使用各自方向的坐标和逐面 UV。独立物品栏模型用 `minecraft:item_visual` 加载上游 12 单位立方体及其原贴图，缩放已在独立测试包中确认。

0.2.5 的实机色标显示，四个水平连接臂的顶面把原贴图的 V 起点放到了两臂中缝。0.2.6 仅在这四个面用负 V 范围翻转取样，让贴图深边回到管芯端。回归时检查东西、南北直线的顶面中缝。

0.3.0 将 `query.is_connect` 放入 `minecraft:geometry.bone_visibility`，游戏日志记录表达式解析失败并拒绝注册方块。0.3.1 恢复了注册，实机显示的新版世界模型只有管芯。0.3.2 将管芯和六个连接臂写入同一个世界模型。服务端在放置、拆除、邻接发生变化或区块加载后刷新 `enderio:connected_*` 方块状态。模型通过 `query.block_state` 读取这些状态，选中框和碰撞盒继续通过网易 `netease:aabb` 查同种导管的邻接关系。

## 文件结构

```text
behavior_pack_enderio/
  EnderIOScripts/
    modMain.py             ModSDK 模组入口
    server.py              服务端事件和方块实体读写
    conduits/
      bundle.py            导管束的存档格式和默认部件
  netease_blocks/          方块及其组件
  netease_items_beh/       物品行为
  netease_recipes/         合成和烧制配方
resource_pack_enderio/
  blocks.json              方块外观与声音
  models/blocks/           基岩版方块几何和独立 3D 物品模型
  netease_items_res/       物品显示属性
  textures/                物品、方块和对应图集
  texts/                   简中显示文本
```

导管束方块使用稳定 ID `enderio:conduit_bundle`。当前用它的原生方块物品完成放置和回收，游戏内显示为“物品导管”。放置时方块实体创建版本为 1 的导管束数据，初始包含 `enderio:item` 部件。以后同格安装其他导管时，继续在这份导管束数据中记录部件和逐面配置。

## 在 MC Studio 中测试

将 `behavior_pack_enderio/` 和 `resource_pack_enderio/` 放在导入 ZIP 的根目录。打包前在行为包中创建空的 `entities/` 目录，并确认 ZIP 保留 `behavior_pack_enderio/entities/` 目录条目。将两套包加载到同一个测试世界。

新版 ZIP 通过本地检查后，清理项目目录里的旧版验收 ZIP。

在项目目录运行 `python -B -m unittest discover -s tests`，可以检查六向连接状态、区块重载以及世界模型与碰撞盒的对应关系。

使用以下命令获取物品，或在工作台和熔炉中验证配方。

```mcfunction
/give @s enderio:binder_composite
/give @s enderio:conduit_binder
/give @s enderio:pulsating_iron_nugget
/give @s enderio:conduit_bundle
```

在同一验收包中确认 `enderio:conduit_bundle` 的注册日志、物品栏和快捷栏里的立体管芯图标、手持显示和世界连接。在生存模式放置一根，确认只显示方块中央的导管芯。在中央导管的上下、东西、南北依次放置相邻导管，确认每次仅对应的两段管臂朝彼此伸出，准心选中范围和碰撞范围随外观改变。拆掉任一邻居后，对应方向应收回，其余方向应保持连接。用一对横跨区块边界的导管重复连接检查，保存重进后再确认连接，并用镐拆除、捡回和再次放置。这一阶段的连接臂用于外观与碰撞，搬运逻辑随后接入。
