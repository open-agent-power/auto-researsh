# AgentArts 材料演示样本 mb-steels-101 的接续

原冻结评测显式排除开发样本 `101` 和 `108`。标准打包器只从其余样本选一例多重匹配和一例缺件，所以原目录仅包含 `mb-steels-058`、`mb-steels-139`，目录 SHA-256 为 `25313c83bd2069d1b96339cad481a55628e7cacf7114001df300289740ec5255`。本次重新核对原冻结方案、目录、代码和提示的哈希，原文件均保持不变。 [原两例节点与绑定](p4-agentarts-material-staging-20261123.md)

另建单例诊断，引用已完成的原生评分行动 `action-66187e37ad2913f91667fbd2a20e0aea`，结果 SHA-256 为 `7e01c0aaa9acc70a36500034dbd5bab2da952fed26fbed6a098f548e6f7f70c7`。定位器从保存预测中找到最大误差样本 `mb-steels-101`，核对完整原档与 companion 后回连 Citrine v3 `/542`，原行 51047–51141。原档 SHA-256 为 `32603701bf9291cd525deee61e789a1c653c0932927dcec044c2947968cde7c5`。本轮复用原评分，未重跑评分或使用研究项目额度。 [原生评分与出处核对](p3-matbench-original-locator-20261123.md)

本机逐段运行原查询、审计和结果校验代码，只替换了内嵌目录。查询得到 `/542`。固定操作者决定 `read_matches` 后，审计返回观察 `163adb6e495191dd7832f450322cf365c856c5d67bf571ca89faf8097963ec08`，第二决定引用该观察和 `/542`，实际返回 816 °C。原件的屈服强度为 1233.3 MPa，温度阶段和试样身份仍待原实验记录。用旧 058 观察编号替换会被拒绝。LLM、云端运行和拟合均为零。 [原实验出处缺口](p3-matbench-101-primary-source-20261123.md)

独立诊断文件已复制到云电脑仓库的 `runs/continuous-20261123-second/agentarts-diagnostic-101/`，独立评审原目录为 `/workspace/scratch/matbench-101-agentarts-diagnostic/`。核对中国站账户、`cn-southwest-2` 区域和可用额度后，在单独的 101 草稿沿现有七节点装载 `lookup-node.py`、`audit-node.py`、`followup-node.py` 和 `prompts.json`。开始输入取 `query.json` 的字符串 `{"row":"mb-steels-101"}`。第一轮审计引用本次查询结果和第一决定。第二决定必须返回本次审计实际生成的新观察编号，结果校验再读取审计输出和第二决定。云端验收需留原节点结果、平台 Trace 和实测用量，原 058/139 草稿沿原输入保留。

云电脑的手工配置输入包位于 `runs/continuous-20261123-second/agentarts-101-operator-pack/agentarts-matbench-101-operator-input.zip`，包含五份原样输入、逐字段七节点绑定、说明及清单。两次构建字节一致，SHA-256 为 `701dee7a2e07ff290b610bfe67c29602133c43c9832be2b255d72e42e9c80c98`。此包从已定位的 101 样本开始。平台真实 Trace、完整材料流程和回流仍待验收。

完整原档与 `steel_strength.json.gz` 保持在 `/workspace/scratch/p3-matbench-original-locator-verification/`。独立诊断目录内的 `original-542.excerpt.json` 和 `verification.json` 分别保存原对象与实际三步回执。回执 SHA-256 为 `535be3cb1db0be79f79e371ebaee6f82a4d2d0897d880e6792fe069353f1f56f`。
