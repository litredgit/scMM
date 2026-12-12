import { finishExport } from './fixtures'
import { navigate, test, expect, type Page } from './fixtures'
import { createProject as create } from './support/project'

test.use({ actionTimeout: 15000 })

async function noError(page: Page) {
  await expect(page.getByRole('alert')).toHaveCount(0)
}

test('raw plots, spawned cell preview, detached extraction and explicit review', async ({
  page,
}) => {
  test.setTimeout(90000)
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))
  await create(page, 'Vue 原始谱提取')
  await page.getByRole('button', { name: '＋ 添加原始文件' }).click()
  await page.getByRole('button', { name: /extract.mzML/ }).click()
  await page.getByRole('button', { name: '添加 1 个文件', exact: true }).click()
  await navigate(page, '/raw')
  await page.getByRole('button', { name: '打开原始文件', exact: true }).click()
  await expect(page.locator('.js-plotly-plot')).toBeVisible()
  await expect(page.getByLabel('baseline_filter_size', { exact: true })).toHaveCount(0)
  await expect(page.getByLabel('feature_snr_threshold', { exact: true })).toBeVisible()
  if (
    !(await page
      .locator('summary')
      .filter({ hasText: /^特征保留$/ })
      .evaluate((el) => (el.parentElement as HTMLDetailsElement).open))
  )
    await page
      .locator('summary')
      .filter({ hasText: /^特征保留$/ })
      .click()
  await expect(page.getByLabel('feature_snr_threshold', { exact: true })).toBeVisible()
  if (
    !(await page
      .locator('summary')
      .filter({ hasText: /^细胞识别$/ })
      .evaluate((el) => (el.parentElement as HTMLDetailsElement).open))
  )
    await page
      .locator('summary')
      .filter({ hasText: /^细胞识别$/ })
      .click()
  await expect(page.getByLabel('cell_min_signal', { exact: true })).toHaveValue('100000')
  const panel = page.locator('.raw-parameter-panel')
  await expect(panel.getByLabel('cell_min_signal', { exact: true })).toHaveAttribute(
    'inputmode',
    'decimal',
  )
  for (const [label, value] of Object.entries({ ref_mz: '150', mz_min: '140', mz_max: '160' }))
    await page.getByLabel(label, { exact: true }).fill(value)
  await expect(page.getByRole('button', { name: '提取方法：snr说明', exact: true })).toHaveCount(0)
  await expect(page.getByRole('combobox', { name: 'extraction_method' })).toHaveCount(0)
  await page.screenshot({ path: test.info().outputPath('raw-compact-desktop.png'), fullPage: true })
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true)
  await expect
    .poll(() =>
      panel.locator('input:visible').evaluateAll((inputs) =>
        inputs.every((input) => {
          const box = input.getBoundingClientRect(),
            parent = input.closest('.raw-parameter-panel')!.getBoundingClientRect()
          return box.width > 0 && box.left >= parent.left && box.right <= parent.right
        }),
      ),
    )
    .toBe(true)
  await page.screenshot({
    path: test.info().outputPath(`raw-compact-1920.png`),
    fullPage: true,
  })
  await page.getByRole('button', { name: '展开全部参数', exact: true }).click()
  await page.getByLabel('reference_ppm_tol', { exact: true }).fill('50')
  await page.getByRole('tab', { name: '细胞与噪声', exact: true }).click()
  await page.getByLabel('baseline_filter_size', { exact: true }).fill('5')
  await page.getByRole('tab', { name: '计算资源', exact: true }).click()
  await page.getByLabel('n_jobs', { exact: true }).fill('1')
  await page.getByRole('tab', { name: '合谱与对齐', exact: true }).click()
  for (const [label, value] of Object.entries({
    ppm_tol: '500',
    resolution: '5000',
    resample_points_per_fwhm: '2',
  }))
    await page.getByLabel(label, { exact: true }).fill(value)
  await page.getByRole('tab', { name: '合谱与对齐', exact: true }).press('ArrowLeft')
  await expect(page.getByRole('tab', { name: '细胞与噪声', exact: true })).toBeFocused()
  await expect(page.getByLabel('baseline_filter_size', { exact: true })).toHaveValue('5')
  await page.getByRole('button', { name: '收起扩展参数', exact: true }).click()
  await page.getByRole('button', { name: '展开全部参数', exact: true }).click()
  await expect(page.getByLabel('baseline_filter_size', { exact: true })).toHaveValue('5')
  await page.getByRole('tab', { name: '合谱与对齐', exact: true }).click()
  await expect(page.getByLabel('resolution', { exact: true })).toHaveValue('5000')
  await page.screenshot({ path: test.info().outputPath('raw-expanded-1440.png'), fullPage: true })
  await page.getByRole('button', { name: '收起扩展参数', exact: true }).click()
  await page.getByRole('button', { name: '应用参数', exact: true }).click()
  await noError(page)
  await page.getByRole('button', { name: '单扫描', exact: true }).click()
  await page.getByRole('button', { name: '下一帧', exact: true }).click()
  await expect(page.getByLabel('scan_index（从 0 开始）', { exact: true })).toHaveValue('1')
  await page.getByLabel('scan time（秒）', { exact: true }).fill('20')
  await page.getByLabel('scan time（秒）', { exact: true }).press('Tab')
  await expect(page.getByLabel('scan_index（从 0 开始）', { exact: true })).toHaveValue('20')
  await page.getByRole('button', { name: 'TIC', exact: true }).click()
  await expect(page.locator('.js-plotly-plot')).toBeVisible()
  await panel.getByRole('button', { name: '预览细胞窗口', exact: true }).click()
  await expect(page.getByText('检出 0 个细胞；预览不会直接建立当前数据。')).toBeVisible({
    timeout: 30000,
  })
  if (!(await page.getByLabel('cell_min_signal', { exact: true }).isVisible()))
    if (
      !(await page
        .locator('summary')
        .filter({ hasText: /^细胞识别$/ })
        .evaluate((el) => (el.parentElement as HTMLDetailsElement).open))
    )
      await page
        .locator('summary')
        .filter({ hasText: /^细胞识别$/ })
        .click()
  await page.getByLabel('cell_min_signal', { exact: true }).fill('0')
  const appliedThreshold = page.waitForResponse(
    (r) => r.url().endsWith('/workspace/parameters') && r.request().method() === 'PUT',
  )
  await page.getByRole('button', { name: '应用参数', exact: true }).click()
  expect((await appliedThreshold).ok()).toBe(true)
  await panel.getByRole('button', { name: '预览细胞窗口', exact: true }).click()
  await expect(page.getByText('检出 2 个细胞；预览不会直接建立当前数据。')).toBeVisible({
    timeout: 30000,
  })
  await noError(page)
  await navigate(page, '/extraction')
  const sources = page.locator('.feature-source')
  await expect(sources.getByLabel('特征来源')).toHaveValue('shared')
  await sources.getByText('上传 m/z 清单', { exact: true }).click()
  await sources.getByLabel('文件', { exact: true }).setInputFiles({
    name: 'targets.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('mz,name\n150,detected\n155,absent\n900,outside\n'),
  })
  await sources.getByRole('button', { name: '导入清单', exact: true }).click()
  await expect(sources.getByLabel('m/z 清单')).toHaveValue(/^[a-f0-9]{32}$/)
  await sources.getByRole('button', { name: '查看清单', exact: true }).click()
  await expect(sources.getByText('155', { exact: true })).toBeVisible()
  await sources.getByRole('button', { name: '应用特征来源', exact: true }).click()
  await page.getByRole('button', { name: '检查参数与输入', exact: true }).click()
  await expect(page.getByRole('heading', { name: '逐样本细胞提取参数' })).toBeVisible()
  await page.getByRole('button', { name: '生成叠加谱', exact: true }).click()
  await expect(page.getByRole('button', { name: '查看叠加谱', exact: true })).toBeVisible({
    timeout: 30000,
  })
  await page.getByRole('button', { name: '查看叠加谱', exact: true }).click()
  const preparation = page.locator('.extraction-preparation .batch-spectrum')
  await preparation.getByLabel('输入待纳入或排除的 m/z').fill('155')
  await preparation.getByRole('button', { name: '排除', exact: true }).click()
  await expect(preparation.getByLabel('纳入 155', { exact: true })).not.toBeChecked()
  await preparation.getByRole('button', { name: '纳入', exact: true }).click()
  await expect(preparation.getByLabel('纳入 155', { exact: true })).toBeChecked()
  const preparedGraph = preparation.locator('.js-plotly-plot')
  await expect(preparedGraph.locator('.nsewdrag').first()).toBeVisible()
  const readAxes = () =>
    preparedGraph.evaluate((el) => {
      type Axis = { range: [number, number]; _offset: number; d2p(value: number): number }
      const graph = el as HTMLElement & {
        _fullLayout: { xaxis: Axis; yaxis: Axis }
        data: {
          x: number[]
          y: number[]
          customdata?: number[]
        }[]
      }
      const { xaxis, yaxis } = graph._fullLayout
      const trace = graph.data.find((row) => row.customdata?.includes(150))!
      const index = trace.customdata!.indexOf(150)
      const rect = graph.getBoundingClientRect()
      return {
        x: xaxis.range,
        y: yaxis.range,
        peakX: rect.left + xaxis._offset + xaxis.d2p(150),
        peakY: rect.top + yaxis._offset + yaxis.d2p(trace.y[index]!),
      }
    })
  await preparedGraph.scrollIntoViewIfNeeded()
  const originalAxes = await readAxes()
  const drag = (await preparedGraph.locator('.nsewdrag').first().boundingBox())!
  await page.mouse.move(Math.max(drag.x + 8, originalAxes.peakX - 90), drag.y + 30)
  await page.mouse.down()
  await page.mouse.move(Math.min(drag.x + drag.width - 8, originalAxes.peakX + 90), drag.y + 100, {
    steps: 8,
  })
  await page.mouse.up()
  await expect.poll(async () => (await readAxes()).x).not.toEqual(originalAxes.x)
  const zoomed = await readAxes()
  expect(zoomed.y).toEqual(originalAxes.y)
  await page.mouse.click(zoomed.peakX, zoomed.peakY)
  await expect(preparation.getByLabel('纳入 150', { exact: true })).not.toBeChecked()
  await expect.poll(async () => (await readAxes()).x).toEqual(zoomed.x)
  await preparation.getByRole('button', { name: '仅 X 缩放', exact: true }).click()
  await expect(preparation.getByRole('button', { name: 'X、Y 缩放', exact: true })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  await preparation.getByRole('button', { name: 'X、Y 缩放', exact: true }).click()
  await preparation.getByRole('button', { name: '导出保留峰 CSV' }).click()
  await page.getByRole('button', { name: '预览 CSV', exact: true }).click()
  await expect(page.getByText('当前预览 1 行 × 2 列')).toBeVisible()
  await expect(page.getByRole('columnheader', { name: 'intensity' })).toBeVisible()
  await page.keyboard.press('Escape')
  await preparation.getByLabel('纳入 150', { exact: true }).check()
  await page.getByRole('button', { name: '按所选峰预览细胞' }).click()
  await expect(page.getByRole('button', { name: '收起预览', exact: true })).toBeVisible({
    timeout: 30000,
  })
  await page.getByRole('button', { name: '收起预览', exact: true }).click()
  await page.getByRole('button', { name: '开始提取', exact: true }).click()
  await expect(page.getByLabel('extract · 2 细胞', { exact: true })).toBeVisible({ timeout: 30000 })
  const reviewRow = page
    .getByRole('row')
    .filter({ has: page.getByLabel('extract · 2 细胞', { exact: true }) })
  await reviewRow.getByLabel('extract · 2 细胞', { exact: true }).check()
  await reviewRow.getByRole('button', { name: '查看信号', exact: true }).click()
  const signalGraph = page
    .locator('.batch-task-panel .plot-shell:not(.cell-net .plot-shell)')
    .first()
    .locator('.js-plotly-plot')
  await expect(signalGraph).toBeVisible()
  const diagnostic = page.locator('.batch-task-panel .cell-net')
  await expect(diagnostic.locator(':scope > summary')).toHaveText('净信号与阈值')
  await diagnostic.locator(':scope > summary').click()
  await expect(diagnostic.locator('.js-plotly-plot')).toBeVisible()
  await diagnostic.locator(':scope > summary').click()
  const axes = await signalGraph.evaluate((element) => {
    const layout = (
      element as HTMLElement & {
        layout: Record<string, { title?: { text?: string }; fixedrange?: boolean }>
      }
    ).layout
    return { time: layout.xaxis?.title?.text, lockedY: layout.yaxis?.fixedrange }
  })
  expect(axes).toEqual({ time: 'RT (min)', lockedY: true })
  await signalGraph.locator('.scatterlayer .trace .points path.point').last().click({ force: true })
  await expect(page.getByLabel('选择细胞窗口')).not.toHaveValue('')
  const cellPlot = page.getByRole('region', { name: '所选细胞质谱' }).locator('.js-plotly-plot')
  await expect(cellPlot).toBeVisible()
  expect((await cellPlot.boundingBox())!.y).toBeGreaterThan((await signalGraph.boundingBox())!.y)
  await page.screenshot({ path: test.info().outputPath('cell-review-desktop.png'), fullPage: true })
  await page.getByRole('button', { name: '收起细胞谱', exact: true }).click()
  await expect(page.getByLabel('选择细胞窗口')).toHaveValue('')
  await expect(signalGraph).toBeVisible()
  await page
    .locator('.review-signal-panel')
    .getByRole('button', { name: '收起信号', exact: true })
    .click()
  await expect(signalGraph).toHaveCount(0)
  await reviewRow.getByRole('button', { name: '查看信号', exact: true }).click()
  await expect(signalGraph).toBeVisible()
  await page.getByRole('button', { name: '比较所选成功样本的 QC', exact: true }).click()
  await page.getByRole('button', { name: '建立当前数据集', exact: true }).click()
  await expect(
    page.getByText('当前数据集已建立，可前往特征注释或数据检查。项目仍需主动保存。', {
      exact: true,
    }),
  ).toBeVisible()
  await expect(page.getByRole('link', { name: '进入数据检查 →', exact: true })).toBeVisible()
  await expect(page.getByRole('link', { name: '前往特征注释 →', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '下载提取原始矩阵 CSV', exact: true }).click()
  await page.getByRole('combobox', { name: '预览细胞' }).selectOption('strongest')
  await page.getByRole('button', { name: '预览 CSV', exact: true }).click()
  await expect(page.getByText(/^当前预览 2 行/)).toBeVisible()
  const original = await finishExport(page, 'CSV 导出', '下载 CSV')
  expect(original.suggestedFilename()).toBe('extracted-matrix.csv')
  const originalStream = await original.createReadStream()
  const originalChunks = []
  for await (const chunk of originalStream!) originalChunks.push(chunk)
  const originalCSV = Buffer.concat(originalChunks).toString('utf8')
  expect(originalCSV).toMatch(/^Sample,Label,/)
  expect(originalCSV.trim().split('\n')).toHaveLength(3)
  expect(originalCSV).toContain(',extract,')
  const spectrum = page.locator('.batch-task-panel .batch-spectrum')
  await spectrum.getByRole('button', { name: '查看叠加谱', exact: true }).click()
  await expect(spectrum.getByRole('row').filter({ hasText: '已保留' })).toContainText('150')
  await expect(spectrum.getByRole('row').filter({ hasText: '未保留' })).toContainText('155')
  await expect(
    spectrum.locator('.annotation-text').filter({ hasText: /^150\.0000$/ }),
  ).toBeVisible()
  await spectrum.screenshot({ path: test.info().outputPath('target-spectrum-desktop.png') })
  await spectrum.getByRole('row').filter({ hasText: '已保留' }).getByRole('button').click()
  await expect(spectrum.getByRole('button', { name: '上一视图', exact: true })).toBeEnabled()
  await spectrum.getByRole('button', { name: '保存为清单', exact: true }).click()
  await expect(
    page.getByRole('status').filter({ hasText: '清单已加入此项目的特征来源' }),
  ).toBeVisible()
  await page.getByRole('button', { name: '下一步：选择统计分析数据 →', exact: true }).click()
  await expect(page).toHaveURL(/\/statistics$/)
  await navigate(page, '/preprocess')
  await expect(page.locator('.project-heading')).toContainText(/2\s+细胞 ×\s+1 特征/)
  await navigate(page, '/annotation')
  const annotation = page.getByRole('region', { name: '谱图注释与关联峰' })
  await expect(annotation.locator('.js-plotly-plot')).toContainText('Summed MS1 spectrum')
  await annotation
    .getByRole('complementary', { name: '峰列表' })
    .getByRole('button', { name: /150\.0000/ })
    .click()
  await annotation.getByRole('button', { name: '细胞分布与谱图' }).click()
  await expect(annotation.getByRole('region', { name: '细胞强度分布' })).toContainText('2 个细胞')
  await noError(page)
  expect(errors).toEqual([])
})

test('two completed batches compare without replacing data, link signal axes and recycle an unused batch', async ({
  page,
}) => {
  test.setTimeout(90000)
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto('/')
  await page
    .getByRole('row')
    .filter({ hasText: '两批次比较合成项目' })
    .getByRole('button', { name: '打开项目 →' })
    .click()
  await navigate(page, '/extraction')
  const selectedBatch = page.getByLabel('处理批次', { exact: true })
  const reviewSample = page.getByRole('checkbox', { name: /^中文样本 ·/ })
  await expect(reviewSample).toBeChecked()
  await reviewSample.uncheck()
  const refreshed = page.waitForResponse((r) => r.url().endsWith('/extraction/batches'))
  await page.getByRole('button', { name: '刷新批次', exact: true }).click()
  expect((await refreshed).ok()).toBe(true)
  await expect(reviewSample).not.toBeChecked()
  await expect(page.getByText('矩阵范围', { exact: true })).toHaveCount(0)
  await page.getByRole('button', { name: '下载提取原始矩阵 CSV', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'CSV 导出', exact: true })
  await dialog.getByText('CSV 标签设置', { exact: true }).click()
  const labels = dialog.locator('.csv-labels')
  await expect(labels).toBeVisible()
  const panelBox = (await labels.boundingBox())!
  expect(panelBox.width).toBeGreaterThan(260)
  expect(panelBox.x).toBeGreaterThanOrEqual(0)
  expect(panelBox.x + panelBox.width).toBeLessThanOrEqual(1920)
  const matrixRequest = page.waitForRequest((r) => r.url().endsWith('/results/matrix/download'))
  const matrixDownload = finishExport(page, 'CSV 导出', '下载 CSV')
  expect((await matrixRequest).postDataJSON().batch_path).toBe(await selectedBatch.inputValue())
  expect((await matrixDownload).suggestedFilename()).toBe('extracted-matrix.csv')
  await expect(page.getByRole('heading', { name: '当前矩阵', exact: true })).toHaveCount(0)
  const panel = page.locator('.batch-comparison')
  await panel.locator(':scope > summary').click()
  const compared = page.waitForResponse((r) => r.url().endsWith('/extraction/compare'))
  await panel.getByRole('button', { name: '比较两个批次', exact: true }).click()
  const response = await compared
  expect(response.ok()).toBeTruthy()
  const result = await response.json()
  expect(result.samples[0].input).toBe('same')
  expect(result.samples[0].name_A).toBe('中文样本')
  expect(result.export_tables.cells).toContain('中文样本')
  expect(
    result.parameters.some(
      (row: { parameter: string; changed: boolean }) => row.parameter === 'cell_snr' && row.changed,
    ),
  ).toBe(true)
  await expect(panel.getByText('相同输入身份', { exact: true }).first()).toBeVisible()
  await expect(panel.locator('.js-plotly-plot')).toHaveCount(2)
  await panel.getByRole('tab', { name: '同一样本信号', exact: true }).click()
  await panel.getByRole('button', { name: '并排查看两批信号', exact: true }).click()
  const signals = panel.locator('.comparison-signals .js-plotly-plot:visible')
  await expect(signals).toHaveCount(2)
  await signals.first().evaluate((el) => {
    const graph = el as HTMLElement & {
      layout: {
        xaxis: { range: number[]; autorange: boolean }
      }
      emit: (name: string, value: unknown) => void
    }
    graph.layout.xaxis.range = [5, 15]
    graph.layout.xaxis.autorange = false
    graph.emit('plotly_relayout', { 'xaxis.range': [5, 15] })
  })
  await expect
    .poll(() =>
      signals
        .last()
        .evaluate(
          (el) =>
            (el as HTMLElement & { layout: { xaxis: { range: number[] } } }).layout.xaxis.range,
        ),
    )
    .toEqual([5, 15])
  await panel.getByRole('tab', { name: '逐样本 QC', exact: true }).click()
  await panel.getByRole('button', { name: '下载完整细胞 QC 对比 CSV', exact: true }).click()
  const download = finishExport(page, 'CSV 导出', '下载 CSV')
  expect((await download).suggestedFilename()).toBe('batch-comparison-cells.csv')
  await page.screenshot({ path: test.info().outputPath('batch-comparison.png'), fullPage: true })
  await panel.locator(':scope > summary').click()
  await page.getByRole('button', { name: '移入回收站', exact: true }).click()
  await expect(page.getByRole('button', { name: '执行移入回收站', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '执行移入回收站', exact: true }).click()
  await expect(
    page.getByLabel('处理批次', { exact: true }).locator('option:not([value=""])'),
  ).toHaveCount(1)
  await noError(page)
  expect(errors).toEqual([])
})

test('stop preparation uses the workspace mutation response', async ({ page }) => {
  await create(page, 'Vue 停止合谱')
  let stopped = false
  await page.route('**/api/v1/workspace/extraction/batches', (route) =>
    route.fulfill({
      json: [
        {
          path: 'synthetic-preparation',
          prepare_only: true,
          status: stopped ? 'stopped' : 'running',
          message: stopped ? '已停止' : '正在合谱',
          samples: [],
        },
      ],
    }),
  )
  await page.route('**/api/v1/workspace/extraction/stop', async (route) => {
    expect(route.request().postDataJSON().path).toBe('synthetic-preparation')
    const headers = route.request().headers()
    const response = await page.request.get('/api/v1/workspace', {
      headers: { 'X-SCMM-Workspace': headers['x-scmm-workspace']!, 'X-SCMM-Client': 'web' },
    })
    expect(response.ok()).toBe(true)
    stopped = true
    await route.fulfill({ json: await response.json() })
  })
  await navigate(page, '/extraction')
  await page.getByRole('button', { name: '停止合谱', exact: true }).click()
  await expect(page.getByRole('heading', { name: '提取', exact: true })).toBeVisible()
  await expect(page.getByText('已停止', { exact: true })).toBeVisible()
})

test('file browser resumes an interrupted directory read after navigation', async ({ page }) => {
  await create(page, '回到文件目录')
  let release!: () => void
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  let reads = 0
  await page.route('**/storage/entries?*', async (route) => {
    if (++reads === 1) await held
    await route.continue()
  })
  try {
    await page.getByRole('button', { name: '＋ 添加原始文件' }).click()
    await expect.poll(() => reads).toBe(1)
    await expect(page.getByText('正在读取目录…', { exact: true })).toBeVisible()
    await navigate(page, '/raw')
    release()
    await navigate(page, '/samples')
    await expect(page.getByRole('button', { name: '打开路径', exact: true })).toBeEnabled()
    await expect(page.getByRole('button', { name: /^▤ extract[.]mzML/ })).toBeVisible()
    expect(reads).toBe(2)
  } finally {
    release()
  }
})
