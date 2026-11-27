# 末影接口

面向网易《我的世界》基岩版 ModSDK 的末影接口模组。当前版本包含粘合胚料、导管粘合剂和脉冲铁粒，以及对应的配方。玩家可见的名称和界面文本使用简体中文。

## 在 MC Studio 中测试

将 `behavior_pack_enderio/` 和 `resource_pack_enderio/` 放在导入 ZIP 的根目录。打包前在行为包中创建空的 `entities/` 目录，并确认 ZIP 保留 `behavior_pack_enderio/entities/` 目录条目。将两套包加载到同一个测试世界。

使用以下命令获取物品，或在工作台和熔炉中验证配方。

```mcfunction
/give @s enderio:binder_composite
/give @s enderio:conduit_binder
/give @s enderio:pulsating_iron_nugget
```
