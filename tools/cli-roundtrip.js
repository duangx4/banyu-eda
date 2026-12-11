// Runs in the editor invoked by lceda-pro, once per fresh session.
const { phase, marker } = __CLI__.args;
const project = await eda.dmt_Project.getCurrentProjectInfo();
if (!project || !await eda.dmt_Project.waitForReady(project.uuid, 30000)) {
    throw Error('Project tree did not finish loading');
}
const boards = await eda.dmt_Board.getAllBoardsInfo();
if (boards.length !== 1) {
    throw Error('Expected one regulator board, got ' + boards.length + ' in ' + project.friendlyName);
}
const { name: boardName, schematic, pcb } = boards[0];
const [page] = schematic.page;

async function openDocument(uuid) {
    const tab = await eda.dmt_EditorControl.openDocument(uuid);
    if (!tab || !await eda.dmt_EditorControl.waitForDocumentReady(tab, 30000)) {
        throw Error('Document did not load: ' + uuid);
    }
    const active = await eda.dmt_SelectControl.getCurrentDocumentInfo();
    if (active?.uuid !== uuid || active.parentProjectUuid !== project.uuid) {
        throw Error('Unexpected active document');
    }
}

async function readTexts() {
    const stable = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 30000 });
    if (!stable.ok) throw Error('Schematic not consistent: ' + JSON.stringify(stable));
    const texts = await eda.sch_PrimitiveText.getAll();
    return {
        total: texts.length,
        markerIds: texts.filter(t => t.getState_Content() === marker).map(t => t.getState_PrimitiveId())
    };
}

async function fileData(file) {
    if (!file?.size) throw Error('Export returned an empty file');
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve({ size: file.size, base64: reader.result.split(',')[1] });
        reader.onerror = () => reject(Error('Could not read ' + file.name));
        reader.readAsDataURL(file);
    });
}

await openDocument(page.uuid);
const texts = await readTexts();
if (phase === 'write') {
    if (texts.markerIds.length) throw Error('Marker already present in fixture');
    const added = await eda.sch_SourcePrimitiveText.add({
        projectId: project.uuid, schematicName: schematic.name, pageName: page.name,
        text: marker, x: 860, y: 38
    });
    if (!added.ok) throw Error('Add text failed: ' + JSON.stringify(added));
    const changed = await readTexts();
    if (changed.markerIds.length !== 1 || changed.total !== texts.total + 1) {
        throw Error('Marker missing or duplicated on canvas');
    }
    const saved = await eda.sch_Document.save();
    if (!saved) throw Error('Save failed');
    const persisted = await eda.sch_SourceDocument.waitForPersistReady({
        projectId: project.uuid, docIds: [page.uuid], timeoutMs: 30000
    });
    if (!persisted.ok || persisted.value?.notApplicable) {
        throw Error('Native project persistence not confirmed: ' + JSON.stringify(persisted));
    }
    return { boardName, schematic: schematic.name, page: page.name, before: texts, after: changed,
             saved, persisted: persisted.value };
}
if (phase !== 'read' || texts.markerIds.length !== 1) throw Error('Marker missing after reopening');
const bom = await fileData(await eda.sch_ManufactureData.getBomFile('regulator', 'csv'));
await openDocument(pcb.uuid);
const parts = await eda.pcb_PrimitiveComponent.getAll();
const designators = parts.map(p => p.getState_Designator()).filter(Boolean);
const gerber = await fileData(await eda.pcb_ManufactureData.getGerberFile('regulator'));
return { page: page.name, pcb: pcb.name, texts, designators, bom, gerber };
