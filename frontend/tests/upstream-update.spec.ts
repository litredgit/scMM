import { finishExport } from './fixtures'
import { test, expect, navigate, preprocessingStep, type Page } from './fixtures'
import { importDataset } from './support/project'

async function module(page: Page, id: string, name: string) {
  const select = page.getByRole('combobox', { name: '分析功能', exact: true, includeHidden: true })
  if (await select.isVisible()) await select.selectOption(id)
  else await page.getByRole('button', { name, exact: true }).click()
}

test('candidate CSV rechecks the active annotation before download', async ({ page }) => {
  await importDataset(page, '候选导出定量来源检查', 'lipids.h5ad')
  await navigate(page, '/annotation')
  await page.getByRole('button', { name: '查找候选', exact: true }).click()
  const run = page.waitForResponse((response) => response.url().endsWith('/lipids/run'))
  await page.getByRole('button', { name: '运行注释与同位素标记', exact: true }).click()
  expect((await run).ok()).toBe(true)
  await navigate(page, '/analysis')
  await module(page, 'exploration', '相关性与集合')
  const panel = page.locator('.exploration')
  await panel.getByLabel('分析方式').selectOption('set_comparison')
  await panel.getByLabel('集合对象').selectOption('candidate')
  await panel.getByLabel('分组列').selectOption('group')
  for (const group of ['A', 'B'])
    await panel.getByRole('checkbox', { name: group, exact: true }).check()
  const plotted = page.waitForResponse(
    (response) =>
      response.url().endsWith('/analysis/plot') &&
      response.request().postDataJSON().kind === 'set_comparison',
  )
  await panel.getByRole('button', { name: '计算并绘图' }).click()
  const plot = await plotted
  expect(plot.ok()).toBe(true)
  const { workspace } = await plot.json()
  const original = await plot.request().allHeaders()
  const headers = Object.fromEntries(
    Object.entries(original).filter(([key]) =>
      ['x-scmm-workspace', 'x-scmm-csrf', 'x-scmm-client'].includes(key),
    ),
  )
  await panel.getByRole('button', { name: '集合成员 CSV 导出' }).click()
  const downloaded = await finishExport(page, 'CSV 导出', '下载 CSV')
  expect(downloaded.suggestedFilename()).toBe('membership.csv')
  await panel.getByRole('button', { name: '交集计数 CSV 导出' }).click()
  const deactivated = await page.request.post('/api/v1/workspace/lipids/activate', {
    headers,
    data: { revision: workspace.revision, version: '' },
  })
  expect(deactivated.ok()).toBe(true)
  const checked = page.waitForResponse((response) => response.url().endsWith('/figures/check'))
  const dialog = page.getByRole('dialog', { name: 'CSV 导出', exact: true })
  await dialog.getByRole('button', { name: '下载 CSV', exact: true }).click()
  expect((await checked).status()).toBe(400)
  await expect(dialog.getByRole('alert')).toContainText('注释版本已失效')
})

test('0.4.0 association density, marginals and complete plot data', async ({ page }) => {
  await importDataset(page, '零点四关联图')
  await navigate(page, '/analysis')
  await module(page, 'exploration', '相关性与集合')
  const panel = page.locator('.exploration')
  await panel.getByLabel('分析方式').selectOption('association')
  await panel.getByLabel('横轴变量', { exact: true }).selectOption('feature:f0')
  await panel.getByLabel('纵轴变量', { exact: true }).selectOption('feature:f1')
  await panel.getByText('点密度、边缘分布与分组', { exact: true }).click()
  await panel.getByLabel('关联图形', { exact: true }).selectOption('contour')
  await panel.getByLabel('横轴边缘').selectOption('histogram')
  await panel.getByLabel('纵轴边缘').selectOption('kde')
  const calculation = page.waitForResponse(
    (response) =>
      response.url().endsWith('/analysis/plot') &&
      response.request().postDataJSON().kind === 'association',
  )
  await panel.getByRole('button', { name: '计算并绘图' }).click()
  const response = await calculation
  expect(response.ok()).toBeTruthy()
  const { value } = await response.json()
  expect(value.data.map((trace: { type: string }) => trace.type)).toEqual(
    expect.arrayContaining(['contour', 'histogram']),
  )
  expect(value.layout.meta.export_tables.analysis_units).toContain('x,y')
  await expect(panel.locator('.js-plotly-plot')).toBeVisible()
  await panel.getByRole('button', { name: '作图数据导出' }).click()
  expect((await finishExport(page, 'CSV 导出', '下载归档')).suggestedFilename()).toMatch(/\.zip$/)
})

test('0.4.0 PCA loadings reuse the saved embedding', async ({ page }) => {
  await importDataset(page, '零点四载荷图')
  await navigate(page, '/analysis')
  await page.getByRole('button', { name: '运行降维', exact: true }).click()
  const panel = page
    .locator('details')
    .filter({ has: page.getByText('PCA 特征载荷', { exact: true }) })
  await page.getByText('PCA 特征载荷', { exact: true }).click()
  await panel.getByLabel('纵轴分量').selectOption({ label: '一维条形图' })
  await panel.getByRole('button', { name: '生成诊断图' }).click()
  await expect(panel.locator('.js-plotly-plot')).toBeVisible()
  await expect(panel.getByRole('button', { name: '读取已保存诊断图' })).toBeEnabled()
  const savedRead = page.waitForResponse(
    (response) =>
      response.url().includes('/analysis/figures/pca_loadings') &&
      response.request().method() === 'GET',
  )
  await panel.getByRole('button', { name: '读取已保存诊断图' }).click()
  expect((await savedRead).ok()).toBeTruthy()
  await expect(panel.locator('.js-plotly-plot')).toBeVisible()
})

test('target correlations, candidate evidence and manual annotation', async ({ page }) => {
  test.setTimeout(120000)
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  await importDataset(page, '上游增强合成检查')
  await navigate(page, '/analysis')
  await module(page, 'exploration', '相关性与集合')
  const panel = page.getByRole('heading', { name: '相关性与集合比较', exact: true }).locator('..')
  await panel.getByLabel('目标变量', { exact: true }).selectOption('feature:f0')
  await panel.getByRole('button', { name: '计算并绘图' }).click()
  await expect(panel.locator('.js-plotly-plot')).toBeVisible()
  await panel.getByRole('button', { name: '作图数据导出' }).click()
  const download = finishExport(page, 'CSV 导出', '下载归档')
  expect((await download).suggestedFilename()).toMatch(/\.zip$/)
  await panel.getByLabel('分析方式').selectOption('set_comparison')
  await panel.getByLabel('分组列').selectOption('group')
  await panel.getByRole('checkbox', { name: 'a', exact: true }).check()
  await panel.getByRole('checkbox', { name: 'b', exact: true }).check()
  await panel.getByRole('button', { name: '计算并绘图' }).click()
  await expect(panel.getByText('所有所选项共有')).toBeVisible()
  await panel.getByLabel('分析方式').selectOption('association')
  await panel.getByLabel('纵轴变量', { exact: true }).selectOption('feature:f1')
  await panel.getByLabel('相关方法').selectOption('spearman')
  await panel.getByRole('button', { name: '计算并绘图' }).click()
  await expect(panel.locator('.association-summary')).toContainText('spearman')
  await expect(panel.locator('.js-plotly-plot')).toBeVisible()
  await navigate(page, '/annotation/evidence')
  const annotations = page.locator('.evidence-input')
  await annotations.getByLabel('注释文件', { exact: true }).setInputFiles({
    name: 'manual.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('f0,人工名称\nf0,重复名称\n'),
  })
  await annotations.getByLabel('首行是表头').selectOption({ label: '否' })
  await annotations.getByLabel(/字段对应/).fill('1=manual_annotation')
  await annotations.getByLabel('导入表匹配列').fill('0')
  await annotations.getByText('指定导入行', { exact: true }).click()
  await annotations.getByLabel('导入行号（可选）').fill('1, 1')
  await expect(annotations.getByRole('button', { name: '预览匹配' })).toBeDisabled()
  await annotations.getByLabel('导入行号（可选）').fill('1')
  await annotations.getByRole('button', { name: '预览匹配' }).click()
  await expect(annotations.getByText('匹配 1 · 歧义 0 · 未匹配 7')).toBeVisible()
  await annotations.getByRole('button', { name: '应用注释', exact: true }).click()
  await annotations.getByRole('button', { name: 'MS/MS 搜索', exact: true }).click()
  const text = 'BEGIN IONS\nTITLE=synthetic\nPEPMASS=150\n100 4\n120 1\nEND IONS\n'
  for (const label of ['实测谱文件', '参考谱库'])
    await annotations
      .getByLabel(label, { exact: true })
      .setInputFiles({ name: 'spectrum.mgf', mimeType: 'text/plain', buffer: Buffer.from(text) })
  await annotations.getByLabel('样本池与适用范围').fill('synthetic pooled sample')
  await annotations.getByLabel('最少匹配碎片').fill('2')
  await annotations.getByRole('button', { name: '搜索候选证据' }).click()
  const records = page.locator('.evidence-records')
  await expect(records.getByLabel('已保存证据记录')).not.toHaveValue('')
  const row = records.locator('.msms-results tbody tr').first()
  await expect(row).toContainText('f0')
  await row.getByRole('button').click()
  await expect(records.locator('.fragment-detail .js-plotly-plot')).toBeVisible()
  await records.getByRole('button', { name: '以此测量峰为关联目标' }).click()
  await records.getByRole('button', { name: '预览关联范围' }).click()
  await expect(records.getByText(/输入版本.+pooled sample/)).toBeVisible()
  await records.getByLabel('证据关联理由').fill('synthetic review')
  await records.getByRole('button', { name: '保存证据关联' }).click()
  await expect(row).toContainText('已关联')
  const downloadEvidence = page.waitForEvent('download')
  await records.getByRole('button', { name: '下载完整证据 JSON' }).click()
  expect((await downloadEvidence).suggestedFilename()).toMatch(/annotation-evidence-.+\.json$/)
  expect(errors).toEqual([])
})

test('reversible cell labels and lasso selection events', async ({ page }) => {
  test.setTimeout(90000)
  await importDataset(page, '可逆筛选合成检查')
  await navigate(page, '/preprocess')
  const panel = page.locator('details.selection-labels')
  await expect(panel).not.toHaveAttribute('open', '')
  await panel.locator('summary').click()
  await panel.getByLabel('保留编号（每行一个）').fill('c0\nc1\nc2')
  await panel.getByRole('button', { name: '保存标签', exact: true }).click()
  await expect(panel.getByText('cell_keep_review · 已启用')).toBeVisible()
  await panel.getByRole('button', { name: '关闭筛选', exact: true }).click()
  await expect(panel.getByText('cell_keep_review · 未启用')).toBeVisible()
  await preprocessingStep(page, 'gate').click()
  await expect(panel).toHaveAttribute('open', '')
  await panel.getByLabel('标签来源').selectOption('lasso')
  await panel.getByLabel('圈选横轴变量').selectOption('feature:f0')
  await panel.getByLabel('圈选纵轴变量').selectOption('feature:f1')
  await panel.getByLabel('圈门上色').selectOption('density')
  await panel.getByRole('button', { name: '绘制圈选图' }).click()
  await expect(panel.locator('.js-plotly-plot')).toBeVisible()
  const graph = panel.locator('.js-plotly-plot')
  await graph.scrollIntoViewIfNeeded()
  await expect(graph.locator('.nsewdrag').first()).toBeVisible()
  const points = await graph.evaluate((element) => {
    const g = element as unknown as {
      _fullData: { x: number[]; y: number[]; customdata: string[][] }[]
      _fullLayout: {
        dragmode: string
        xaxis: { _offset: number; l2p: (v: number) => number }
        yaxis: { _offset: number; l2p: (v: number) => number }
      }
    }
    const layout = g._fullLayout
    if (layout.dragmode !== 'lasso') throw new Error('Selection plot must start in lasso mode')
    const box = element.getBoundingClientRect()
    return Array.from(g._fullData[0]!.x, (value, index) => ({
      x: box.left + layout.xaxis._offset + layout.xaxis.l2p(value),
      y: box.top + layout.yaxis._offset + layout.yaxis.l2p(g._fullData[0]!.y[index]!),
      id: g._fullData[0]!.customdata[index]![0]!,
    }))
  })
  const drag = (await graph.locator('.nsewdrag').first().boundingBox())!
  const inset = 20
  const point = points.find(
    ({ x, y }) =>
      x > drag.x + inset &&
      x < drag.x + drag.width - inset &&
      y > drag.y + inset &&
      y < drag.y + drag.height - inset,
  )
  expect(point).toBeDefined()
  const { x, y } = point!
  await page.mouse.move(x - inset, y - inset)
  await page.mouse.down()
  await page.mouse.move(x + inset, y - inset, { steps: 5 })
  await page.mouse.move(x + inset, y + inset, { steps: 5 })
  await page.mouse.move(x - inset, y + inset, { steps: 5 })
  await page.mouse.move(x - inset, y - inset, { steps: 5 })
  await page.mouse.up()
  await expect(panel.getByText(/已选 [1-9]\d* 个细胞/)).toBeVisible()
  await panel.getByLabel('选择方向').selectOption({ label: '保留未选中项' })
  const saved = page.waitForRequest(
    (request) => request.url().endsWith('/selection-labels') && request.method() === 'POST',
  )
  await panel.getByRole('button', { name: '保存标签', exact: true }).click()
  const body = (await saved).postDataJSON()
  expect(body.ids).toContain(point!.id)
  expect(body.invert).toBe(true)
  await expect(panel.getByText('cell_keep_review · 已启用')).toBeVisible()
  await expect(page.locator('.project-heading')).toContainText(`${64 - body.ids.length} 细胞`)
  await panel.getByRole('button', { name: '关闭筛选', exact: true }).click()
  await expect(page.locator('.project-heading')).toContainText('64 细胞')
})
