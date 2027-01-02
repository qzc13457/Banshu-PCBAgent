// render-shot.js —— 板子截图：把当前 PCB 画布的渲染图落盘为 PNG，供板叔读图做视觉复核/视觉回归。
// 用法：本文件为「函数体」格式（invoke --code-file 会包进 async function run(){...}）。
// 调用前改下面两行：
//   OUT_PATH：PNG 输出绝对路径。建议放工程 output/shots/ 下，命名约定 <board>-<stage>-<n>.png
//             （如 555-before-route-1.png / 555-after-route-1.png）；以 / 或 \ 结尾时自动加时间戳文件名。
//   PCB_UUID：可选，PCB 文档 uuid；填了会先激活该文档（保证截的是 PCB 画布而非原理图）。
// 返回：{ ok, saved, path, size, type, pcbUuid, err }
// 说明：读图（视觉复核）是补充层，几何数值仍以 board-snapshot.js + score-board.py 为准。

// 参数优先级：invoke --args '{"outPath":"...","pcbUuid":"..."}' > 下面硬编码常量
const ARGS = (typeof __CLI__ !== 'undefined' && __CLI__ && __CLI__.args) || {};
const OUT_PATH = ARGS.outPath || "D:/22222/JLCP1/tmp/shots/render.png"; // ← 改成目标路径
const PCB_UUID = ARGS.pcbUuid || ""; // ← 可选：如 "d7756ed7a0dbccff"

const out = { ok: false, saved: false, path: null, size: null, type: null, pcbUuid: null };

try {
  // 1) 可选：先激活 PCB 文档，确保画布焦点在 PCB（不传 tabId 时取焦点画布）
  if (PCB_UUID) {
    await eda.dmt_EditorControl.openDocument(PCB_UUID);
    await eda.dmt_EditorControl.waitForDocumentReady(PCB_UUID, 60000);
    out.pcbUuid = PCB_UUID;
  }

  // 2) 取当前渲染图（不传 tabId：取最后焦点画布，这是验证过的稳定调用；传错 tabId 会失败）
  const blob = await eda.dmt_EditorControl.getCurrentRenderedAreaImage();
  if (!blob) {
    out.err = "blob 为 null：当前焦点可能不在 PCB 画布，或文档未渲染完成（请传 PCB_UUID 先激活文档）";
    return out;
  }

  // 3) 输出路径：目录形式自动补时间戳，避免覆盖
  let path = OUT_PATH;
  if (/[\\/]$/.test(path)) {
    const ts = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
    path = path + "render-" + ts + ".png";
  }

  // 4) 落盘（需 half_offline 模式；路径父目录需已存在）
  const saved = await eda.sys_FileSystem.saveFileToFileSystem(path, blob);
  out.ok = !!saved;
  out.saved = !!saved;
  out.path = path;
  out.size = blob.size;
  out.type = blob.type;
} catch (e) {
  out.err = e.message;
}
return out;
