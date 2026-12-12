import { openImageExport, finishExport } from './fixtures'
import { navigate, renderAfter, test, expect, type Page } from './fixtures'
import { readFile } from 'node:fs/promises'

let pageErrors: string[] = []
test.beforeEach(async ({ page }) => {
  pageErrors = []
  page.on('pageerror', (error) => pageErrors.push(error.message))
})
test.afterEach(() => expect(pageErrors).toEqual([]))

async function importAnalysis(page: Page, name: string, filename = 'analysis.h5ad') {
  if (page.url() === 'about:blank') await page.goto('/')
  else await page.getByRole('link', { name: 'scMM 项目首页', exact: true }).click()
  await page.getByLabel('项目名称', { exact: true }).fill(name)
  await page.getByRole('button', { name: '创建并添加样本' }).click()
  await page.getByRole('button', { name: '导入 H5AD 数据', exact: true }).click()
  await page.getByLabel('服务器存储', { exact: true }).selectOption('Results')
  await page
    .getByRole('button', { name: new RegExp(`^(?:▤ )?${filename.replaceAll('.', '[.]')}\\s`) })
    .click()
  await page.getByRole('button', { name: '检查所选结果', exact: true }).click()
  await page.getByRole('button', { name: '导入并替换当前数据', exact: true }).click()
  await navigate(page, '/analysis')
  await expect(page.getByRole('navigation', { name: '分析功能', exact: true })).toBeVisible()
  if (await page.getByRole('button', { name: '固定参数区', exact: true }).count())
    await page.getByRole('button', { name: '固定参数区', exact: true }).first().click()
}
async function module(page: Page, name: string) {
  await page.getByRole('button', { name, exact: true }).click()
}

test('heatmap selected sample order, pending settings and Cell SVG use one export path', async ({
  page,
}) => {
  test.setTimeout(60000)
  await importAnalysis(page, '热图范围与论文导出')
  await module(page, '热图')
  const panel = page
    .locator('.analysis-module-split')
    .filter({ has: page.getByRole('heading', { name: '特征热图', exact: true }) })
  await panel.getByLabel('特征编号（换行或逗号分隔）').fill('f0\nf1')
  await panel.getByText('样本 · 全部', { exact: true }).click()
  await panel.getByRole('button', { name: '清空样本', exact: true }).click()
  await panel.getByLabel('作图样本 s1', { exact: true }).check()
  await panel.getByLabel('作图样本 s0', { exact: true }).check()
  await panel.getByText('组别 · 全部', { exact: true }).click()
  await panel.getByRole('button', { name: '清空组别', exact: true }).click()
  await panel.getByLabel('作图组别 a', { exact: true }).check()
  const plotted = page.waitForResponse(
    (r) => r.url().endsWith('/analysis/plot') && r.request().postDataJSON().kind === 'heatmap',
  )
  await panel.getByRole('button', { name: '生成热图', exact: true }).click()
  const response = await plotted
  expect(response.ok()).toBeTruthy()
  const figure = (await response.json()).value
  expect(figure.layout.meta.column_order).toEqual([
    ...Array.from({ length: 8 }, (_, i) => `c${i + 8}`),
    ...Array.from({ length: 8 }, (_, i) => `c${i}`),
  ])
  await panel.getByLabel('热图色阶下限').fill('-2')
  await panel.getByLabel('热图色阶上限').fill('2')
  await expect(panel.getByRole('status').filter({ hasText: '设置已编辑' })).toBeVisible()
  await panel.getByRole('button', { name: '生成热图', exact: true }).click()
  const plot = panel.locator('.plot-shell')
  const dialog = await openImageExport(
    page,
    plot.getByRole('button', { name: '图片导出', exact: true }),
  )
  await dialog.getByText('图中文字', { exact: true }).click()
  await plot.getByLabel('论文规格', { exact: true }).selectOption('cell-single')
  await expect(plot.getByLabel('宽度（mm）', { exact: true })).toHaveValue('85')
  await expect(plot.getByLabel('图内显示标题', { exact: true })).not.toBeChecked()
  await expect(plot.getByRole('option', { name: /Analytical Chemistry/ })).toHaveCount(0)
  await dialog.getByRole('button', { name: '预览图片', exact: true }).click()
  await expect(dialog.getByAltText('按导出设置生成的图片预览')).toBeVisible()
  const preview = await dialog
    .getByAltText('按导出设置生成的图片预览')
    .evaluate(async (img) => (await fetch((img as HTMLImageElement).src)).text())
  const direct = await finishExport(page, '图片导出', '下载图片')
  const directSvg = await readFile((await direct.path())!, 'utf8')
  expect(directSvg).toContain('Arial')
  expect(directSvg).not.toContain('Feature heatmap')
  expect(directSvg).toContain('data:image/png;base64')
  expect(directSvg).toEqual(preview)
  await page.screenshot({ path: test.info().outputPath('heatmap-cell-export.png'), fullPage: true })
})

test('embedding colors use the selected intensity layer and display transform', async ({
  page,
}) => {
  await importAnalysis(page, '嵌入强度色标')
  await page.getByRole('button', { name: '运行降维', exact: true }).click()
  await expect(page.locator('.embedding-view .js-plotly-plot')).toBeVisible()
  await page.getByLabel('Color source', { exact: true }).selectOption('feature')
  await page.getByLabel('Color', { exact: true }).selectOption('feature:f0')
  await page.getByText('配色与强度变换', { exact: true }).click()
  await page.getByLabel('着色强度层').selectOption('scmm_input_0')
  await page.getByLabel('连续色标').selectOption('Cividis')
  const result = page.waitForResponse(
    (response) =>
      response.url().endsWith('/analysis/plot') &&
      response.request().postDataJSON()?.options?.transform === 'log1p',
  )
  await page.getByLabel('颜色数值变换').selectOption('log1p')
  await page.getByRole('button', { name: '更新嵌入图', exact: true }).click()
  const response = await result
  expect(response.ok()).toBe(true)
  const { meta, coloraxis } = (await response.json()).value.layout
  expect(meta.parameters).toMatchObject({
    color: 'feature:f0',
    colorscale: 'Cividis',
    transform: 'log1p',
    color_layer: 'scmm_input_0',
  })
  expect(coloraxis.colorbar.title.text).toBe('Intensity (log1p)')
  expect(meta.export_tables.color_values).toContain('raw_color,display_color')
})

test('legacy settings, independent parameters, draft and project reset', async ({ page }) => {
  let legacy = true
  await page.route('**/workspace/analysis', async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    if (legacy)
      body.settings = {
        reduction: { random_state: 73, store_key: 'X_old', scale: true },
        diff: { layer: 'scmm_input_0' },
        colorSource: 'feature',
        color: 'feature:f0',
        latentKey: 'X_old_latent',
        usePca: false,
      }
    await route.fulfill({ response, json: body })
  })
  await importAnalysis(page, '分析设置迁移')
  await expect(page.getByLabel('store_key', { exact: true })).toHaveValue('X_old')
  await expect(page.getByLabel('Color', { exact: true })).toHaveValue('feature:f0')
  await module(page, '监督与 SHAP')
  await expect(page.getByRole('button', { name: '监督与 SHAP', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  )
  await expect(page.getByRole('button', { name: '监督与 SHAP', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  )
  await expect(
    page.getByLabel('random_state', { exact: true }).filter({ visible: true }),
  ).toHaveValue('73')
  await page.getByLabel('random_state', { exact: true }).filter({ visible: true }).fill('91')
  await module(page, '相关网络')
  await expect(page.getByLabel('layer', { exact: true }).filter({ visible: true })).toHaveValue(
    'scmm_input_0',
  )
  await page
    .getByLabel('layer', { exact: true })
    .filter({ visible: true })
    .selectOption({ label: '当前矩阵' })
  let computations = 0
  page.on('request', (request) => {
    if (request.url().endsWith('/analysis/operation')) computations++
  })
  await module(page, '降维')
  await page.getByLabel('random_state', { exact: true }).filter({ visible: true }).fill('12')
  await module(page, '监督与 SHAP')
  await expect(
    page.getByLabel('random_state', { exact: true }).filter({ visible: true }),
  ).toHaveValue('91')
  await navigate(page, '/results')
  await navigate(page, '/analysis')
  await expect(
    page.getByLabel('random_state', { exact: true }).filter({ visible: true }),
  ).toHaveValue('91')
  expect(computations).toBe(0)
  await page.getByRole('button', { name: '保存项目', exact: true }).click()
  await expect(page.locator('.save-state').filter({ hasText: /^已保存$/ })).toBeVisible()
  legacy = false
  await page.getByRole('button', { name: '关闭项目', exact: true }).click()
  await page.getByRole('link', { name: 'scMM 项目首页', exact: true }).click()
  await page
    .getByRole('row')
    .filter({ hasText: '分析设置迁移' })
    .getByRole('button', { name: '打开项目 →' })
    .click()
  await expect(page.getByRole('heading', { name: '预处理', exact: true })).toBeVisible()
  await navigate(page, '/analysis')
  await module(page, '监督与 SHAP')
  await expect(
    page.getByLabel('random_state', { exact: true }).filter({ visible: true }),
  ).toHaveValue('91')
  await expect(page.getByLabel('latent_key', { exact: true })).toHaveValue('X_old_latent')
  await module(page, '相关网络')
  await expect(page.getByLabel('layer', { exact: true }).filter({ visible: true })).toHaveValue(
    '当前矩阵',
  )
  for (const name of ['降维', '差异与 Marker', '相关网络', '监督与 SHAP']) {
    await module(page, name)
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      .toBe(true)
  }
  await page.screenshot({ path: test.info().outputPath(`analysis-1920.png`), fullPage: true })
  legacy = false
  await page.getByRole('button', { name: '关闭项目', exact: true }).click()
  await importAnalysis(page, '分析新项目重置')
  await module(page, '降维')
  await expect(page.getByLabel('store_key', { exact: true })).toHaveValue('X_pca')
  await expect(
    page.getByLabel('random_state', { exact: true }).filter({ visible: true }),
  ).toHaveValue('42')
  await module(page, '监督与 SHAP')
  await expect(page.getByLabel('latent_key', { exact: true })).toHaveValue('X_latent')
  await expect(
    page.getByLabel('random_state', { exact: true }).filter({ visible: true }),
  ).toHaveValue('42')
})

test('whole execution chain stays locked, plot retry and calculation failure retain results', async ({
  page,
}) => {
  await importAnalysis(page, '分析执行互斥')
  await module(page, '相关网络')
  let release!: () => void
  const held = new Promise<void>((resolve) => {
    release = resolve
  })
  let entered!: () => void
  const reading = new Promise<void>((resolve) => {
    entered = resolve
  })
  let hold = true,
    failPlot = true,
    failCalculation = false,
    calculations = 0
  await page.route('**/analysis/results/network?*', async (route) => {
    if (hold) {
      entered()
      await held
      hold = false
    }
    await route.continue()
  })
  await page.route('**/analysis/operation', async (route) => {
    calculations++
    if (failCalculation)
      await route.fulfill({ status: 400, json: { error: { message: '合成计算失败' } } })
    else await route.continue()
  })
  await page.route('**/analysis/plot', async (route) => {
    if (failPlot) {
      failPlot = false
      await route.fulfill({ status: 400, json: { error: { message: '合成绘图失败' } } })
    } else await route.continue()
  })
  await page.getByRole('button', { name: '计算相关网络', exact: true }).click()
  await reading
  await expect(page.getByRole('button', { name: '计算相关网络', exact: true })).toBeDisabled()
  await expect(page.getByRole('button', { name: '应用视图设置', exact: true })).toBeDisabled()
  await page.getByRole('button', { name: '计算相关网络', exact: true }).dispatchEvent('click')
  expect(calculations).toBe(1)
  release()
  await expect(page.getByRole('alert')).toContainText('计算已完成，结果已保留')
  await expect(page.locator('.js-plotly-plot')).toHaveCount(0)
  await expect(page.getByRole('button', { name: '读取相关网络', exact: true })).toBeEnabled()
  await page.getByRole('button', { name: '仅重试读取与绘图', exact: true }).click()
  expect(calculations).toBe(1)
  await expect(page.locator('.js-plotly-plot')).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
  failCalculation = true
  await page.getByRole('button', { name: '计算相关网络', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('合成计算失败')
  await expect(page.locator('.js-plotly-plot')).toBeVisible()
  await expect(page.getByRole('button', { name: '读取相关网络', exact: true })).toBeVisible()
})

for (const staleFailure of [false, true]) {
  test(`late feature ${staleFailure ? 'failure' : 'success'} from a closed project is ignored`, async ({
    page,
  }) => {
    // Slow state reads must finish before the new project's controls accept changes.
    await page.route('**/workspace/analysis', async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 500))
      await route.continue()
    })
    await importAnalysis(page, '迟到响应旧项目')
    let release!: () => void
    const held = new Promise<void>((resolve) => {
      release = resolve
    })
    let entered!: () => void
    const requested = new Promise<void>((resolve) => {
      entered = resolve
    })
    await page.route('**/analysis/features?*', async (route) => {
      if (new URL(route.request().url()).searchParams.get('query') === 'delayed') {
        entered()
        await held
        await route.fulfill(
          staleFailure
            ? { status: 400, json: { error: { message: '旧项目迟到错误' } } }
            : { json: { rows: [{ value: 'OLD', label: '旧项目迟到特征' }], total: 1 } },
        )
      } else await route.continue()
    })
    await page.getByLabel('Color source', { exact: true }).selectOption('feature')
    await page.getByLabel('Search', { exact: true }).fill('delayed')
    await requested
    await page.getByRole('button', { name: '关闭项目', exact: true }).click()
    await importAnalysis(page, '迟到响应新项目')
    const late = page.waitForResponse((response) => response.url().includes('query=delayed'))
    release()
    await late
    await page.getByLabel('Color source', { exact: true }).selectOption('feature')
    await expect(
      page.getByLabel('Color', { exact: true }).locator('option[value="f0"]'),
    ).toHaveCount(0)
    await expect(
      page.getByLabel('Color', { exact: true }).locator('option[value="feature:f0"]'),
    ).toHaveCount(1)
    await expect(page.getByText('旧项目迟到特征', { exact: true })).toHaveCount(0)
    await expect(page.getByRole('alert')).toHaveCount(0)
  })
}

test('PCA axes, stable cell clicks, paper exports and complete heatmap data', async ({ page }) => {
  test.setTimeout(90000)
  await importAnalysis(page, '论文图与细胞联动')
  await page.getByLabel('n_components', { exact: true }).fill('4')
  await page.getByRole('button', { name: '运行降维', exact: true }).click()
  await expect(page.getByLabel('查看嵌入', { exact: true })).toHaveValue('X_pca')
  await page.getByText('高级显示 · 范围与坐标轴', { exact: true }).first().click()
  await page
    .getByRole('combobox', { name: '显示维度', exact: true })
    .selectOption({ label: '三维' })
  const projected = page.waitForResponse(
    (r) =>
      r.url().endsWith('/analysis/plot') &&
      JSON.stringify(r.request().postDataJSON().options.dimensions) === '[1,2,4]',
  )
  await page.getByLabel('Z 轴', { exact: true }).fill('4')
  expect((await projected).ok()).toBe(true)
  await page.getByText('主成分解释率', { exact: true }).first().click()
  await expect(page.getByRole('cell', { name: 'PC4', exact: true })).toBeVisible()
  const embeddingPlot = page.locator('.plot-shell').first()
  async function embeddingSvg() {
    await openImageExport(
      page,
      embeddingPlot.getByRole('button', { name: '图片导出', exact: true }),
    )
    return readFile((await (await finishExport(page, '图片导出', '下载图片')).path())!, 'utf8')
  }
  const originalView = await embeddingSvg()
  await embeddingPlot.locator('.js-plotly-plot').evaluate((el) => {
    const graph = el as HTMLElement & {
      layout: { scene: { camera: unknown } }
      emit: (name: string, value: unknown) => void
    }
    graph.layout.scene.camera = { eye: { x: 2, y: 0.4, z: 0.2 } }
    graph.emit('plotly_relayout', { 'scene.camera': graph.layout.scene.camera })
  })
  const rotatedView = await embeddingSvg()
  const raster = (svg: string) => svg.match(/data:image\/png;base64,[^"]+/g) ?? []
  expect(raster(originalView).length).toBeGreaterThan(0)
  expect(raster(rotatedView)).not.toEqual(raster(originalView))
  const plotDataRequest = page.waitForRequest((request) => request.url().endsWith('/figures/data'))
  await embeddingPlot.getByRole('button', { name: '作图数据导出', exact: true }).click()
  const plotDataDownload = finishExport(page, 'CSV 导出', '下载归档')
  const publication = (await plotDataRequest).postDataJSON().figure.layout.meta.publication
  expect(publication.range).toBe('current')
  expect(publication.viewport['scene.camera'].eye).toEqual({ x: 2, y: 0.4, z: 0.2 })
  await plotDataDownload
  const full = await openImageExport(
    page,
    embeddingPlot.getByRole('button', { name: '图片导出', exact: true }),
  )
  await full.getByLabel('导出范围', { exact: true }).selectOption('full')
  await full.getByRole('button', { name: '关闭', exact: true }).click()
  expect(raster(await embeddingSvg())).not.toEqual(raster(rotatedView))
  await page
    .locator('.js-plotly-plot')
    .first()
    .evaluate((el) => {
      const plot = el as HTMLElement & { emit: (name: string, event: unknown) => void }
      plot.emit('plotly_click', { points: [{ customdata: ['c0'] }] })
      plot.emit('plotly_click', { points: [{ customdata: ['c33'] }] })
    })
  await expect(page.getByRole('heading', { name: '所选细胞质谱' })).toBeVisible()
  await page.getByRole('button', { name: '查看质谱', exact: true }).click()
  const spectra = page
    .locator('.plot-shell')
    .filter({ has: page.getByLabel('图文件名：cell-spectra', { exact: true }) })
  await expect(spectra.locator('.js-plotly-plot')).toBeVisible()
  await openImageExport(page, spectra.getByRole('button', { name: '图片导出', exact: true }), 'pdf')
  const pdf = finishExport(page, '图片导出', '下载图片')
  expect((await pdf).suggestedFilename()).toBe('cell-spectra.pdf')
  await module(page, '热图')
  await page.getByLabel('特征编号（换行或逗号分隔）', { exact: true }).fill('f0\nf1\nf2')
  await page.getByRole('combobox', { name: '列汇总', exact: true }).selectOption('group')
  await page.getByRole('combobox', { name: '均值的样本权重列', exact: true }).selectOption('sample')
  await page
    .getByRole('combobox', { name: '均值权重', exact: true })
    .selectOption({ label: '样本等权' })
  await page.getByRole('button', { name: '生成热图', exact: true }).click()
  const heatmap = page
    .locator('.plot-shell')
    .filter({ has: page.getByLabel('图文件名：heatmap', { exact: true }) })
  await expect(heatmap.locator('.js-plotly-plot')).toBeVisible()
  await heatmap.getByRole('button', { name: '作图数据导出', exact: true }).click()
  const download = finishExport(page, 'CSV 导出', '下载归档')
  expect((await download).suggestedFilename()).toBe('heatmap-data.zip')
  await module(page, '差异与 Marker')
  await page.getByRole('button', { name: '计算分类权重 Marker', exact: true }).click()
  await expect(page.getByRole('columnheader', { name: /符号稳定性/ })).toBeVisible()
})

for (const editTiming of ['before-response', 'after-response', 'no-edit'] as const) {
  test(`maintenance draft cannot overwrite a newer edit ${editTiming}`, async ({ page }) => {
    await importAnalysis(page, `草稿恢复输入保护 ${editTiming}`)
    const workspace = await page.evaluate(() => sessionStorage.getItem('scmm-workspace')!)
    const state = await (
      await page.request.get('/api/v1/workspace', {
        headers: { 'X-SCMM-Workspace': workspace },
      })
    ).json()
    let release!: () => void
    const gate = new Promise<void>((resolve) => {
      release = resolve
    })
    let received = false
    await page.route('**/workspace/maintenance/draft', async (route) => {
      if (route.request().method() !== 'GET') return route.continue()
      received = true
      await gate
      await route.fulfill({
        json: {
          project_path: state.project.path,
          route: '/analysis',
          forms: { '/analysis': [{ key: 'random_state#0', value: '17', checked: false }] },
        },
      })
    })
    await page.clock.install()
    await page.reload()
    await expect.poll(() => received).toBe(true)
    const seed = page.getByLabel('random_state', { exact: true }).filter({ visible: true })
    await expect(seed).toBeVisible()
    const response = page.waitForResponse(
      (value) =>
        value.url().endsWith('/workspace/maintenance/draft') && value.request().method() === 'GET',
    )
    if (editTiming === 'before-response') await seed.fill('91')
    release()
    await renderAfter(page, await response)
    if (editTiming === 'after-response') await seed.fill('91')
    // The deferred DOM restoration is scheduled for 500 ms after hydration.
    await page.clock.runFor(750)
    await expect(seed).toHaveValue(editTiming === 'no-edit' ? '17' : '91')
  })
}

test('draft capture drops forms from the preceding project', async ({ page }) => {
  const drafts: { project_path: string; forms: Record<string, unknown> }[] = []
  page.on('request', (request) => {
    if (request.url().endsWith('/workspace/draft') && request.method() === 'PUT')
      drafts.push(request.postDataJSON().state)
  })
  await importAnalysis(page, '前一个项目草稿')
  await page.getByLabel('store_key', { exact: true }).fill('X_only_previous_project')
  await expect.poll(() => drafts.some((value) => Boolean(value.forms['/analysis']))).toBe(true)
  const previous = drafts.at(-1)!.project_path
  await page.getByRole('button', { name: '关闭项目', exact: true }).click()
  await page.getByRole('link', { name: 'scMM 项目首页', exact: true }).click()
  await page.getByLabel('项目名称', { exact: true }).fill('后一个项目草稿')
  await page.getByRole('button', { name: '创建并添加样本' }).click()
  await expect
    .poll(() =>
      drafts.some((value) => Boolean(value.project_path) && value.project_path !== previous),
    )
    .toBe(true)
  const current = drafts.find(
    (value) => Boolean(value.project_path) && value.project_path !== previous,
  )!
  expect(current.forms['/analysis']).toBeUndefined()
  expect(JSON.stringify(current)).not.toContain('X_only_previous_project')
})

test('clustering parameters execute explicitly and persist across saved project reopen', async ({
  page,
}) => {
  await importAnalysis(page, '聚类高级参数')
  await module(page, '聚类')
  await page.getByLabel('clustering', { exact: true }).selectOption('dbscan')
  await expect(page.getByLabel('eps', { exact: true })).toHaveValue('0.5')
  await expect(page.getByLabel('min_samples', { exact: true })).toHaveValue('5')
  await page.getByLabel('eps', { exact: true }).fill('0.001')
  await page.getByLabel('min_samples', { exact: true }).fill('2')
  await page
    .locator('summary')
    .filter({ hasText: /^聚类高级参数$/ })
    .click()
  await page.getByLabel('聚类距离', { exact: true }).selectOption('manhattan')
  await page.getByLabel('cluster_key', { exact: true }).fill('db_custom')
  const ran = page.waitForResponse(
    (response) =>
      response.url().endsWith('/analysis/operation') &&
      response.request().postDataJSON()?.operation === 'cluster',
  )
  await page.getByRole('button', { name: '运行聚类', exact: true }).click()
  const response = await ran
  expect(response.status()).toBe(200)
  expect(response.request().postDataJSON().options).toMatchObject({
    eps: 0.001,
    min_samples: 2,
    metric: 'manhattan',
  })
  await expect(page.getByRole('alert')).toHaveCount(0)
  await page.getByRole('button', { name: '保存项目', exact: true }).click()
  await expect(page.locator('.save-state').filter({ hasText: /^已保存$/ })).toBeVisible()
  await page.getByRole('button', { name: '关闭项目', exact: true }).click()
  await page.getByRole('link', { name: 'scMM 项目首页', exact: true }).click()
  await page
    .getByRole('row')
    .filter({ hasText: '聚类高级参数' })
    .getByRole('button', { name: '打开项目 →' })
    .click()
  await expect(page.getByRole('heading', { name: '预处理', exact: true })).toBeVisible()
  await navigate(page, '/analysis')
  await module(page, '聚类')
  await expect(page.getByLabel('eps', { exact: true })).toHaveValue('0.001')
  await expect(page.getByLabel('min_samples', { exact: true })).toHaveValue('2')
  await page.getByLabel('clustering', { exact: true }).selectOption('louvain')
  await expect(page.getByLabel('聚类分辨率', { exact: true })).toHaveValue('1')
  await page.getByLabel('聚类分辨率', { exact: true }).fill('0.7')
  await page.getByLabel('cluster_key', { exact: true }).fill('louvain_custom')
  const graph = page.waitForResponse(
    (value) =>
      value.url().endsWith('/analysis/operation') &&
      value.request().postDataJSON()?.operation === 'cluster',
  )
  await page.getByRole('button', { name: '运行聚类', exact: true }).click()
  const graphResult = await graph
  expect(graphResult.status()).toBe(200)
  expect(graphResult.request().postDataJSON().options.resolution).toBe(0.7)
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('exact feature scatter plots manually and reloads a saved exportable figure', async ({
  page,
}) => {
  await importAnalysis(page, '双特征散点闭环')
  await module(page, '双特征散点')
  const x = page.getByLabel('散点横轴特征', { exact: true })
  const y = page.getByLabel('散点纵轴特征', { exact: true })
  await expect(x.locator('option[value="f0"]')).toBeAttached()
  await x.selectOption('f0')
  await y.selectOption('f1')
  await page.getByLabel('散点着色列', { exact: true }).selectOption('group')
  await expect(page.locator('.js-plotly-plot')).toHaveCount(0)
  await page.getByRole('button', { name: '绘制双特征散点', exact: true }).click()
  await expect(page.locator('.js-plotly-plot')).toBeVisible()
  await expect(page.getByLabel('散点回归摘要')).toContainText('有限细胞数：64')
  await page.getByLabel('散点特征搜索', { exact: true }).fill('f3')
  await expect(x).toHaveValue('f0')
  await expect(y).toHaveValue('f1')
  await page.getByRole('button', { name: '作图数据导出', exact: true }).click()
  const download = finishExport(page, 'CSV 导出', '下载归档')
  expect((await download).suggestedFilename()).toMatch(/\.zip$/)
  await page.getByRole('button', { name: '保存项目', exact: true }).click()
  await expect(page.locator('.save-state').filter({ hasText: /^已保存$/ })).toBeVisible()
  await page.getByRole('button', { name: '关闭项目', exact: true }).click()
  await page.getByRole('link', { name: 'scMM 项目首页', exact: true }).click()
  await page
    .getByRole('row')
    .filter({ hasText: '双特征散点闭环' })
    .getByRole('button', { name: '打开项目 →' })
    .click()
  await expect(page.getByRole('heading', { name: '预处理', exact: true })).toBeVisible()
  await navigate(page, '/analysis')
  await module(page, '双特征散点')
  await expect(x).toHaveValue('f0')
  await expect(y).toHaveValue('f1')
  await page.getByRole('button', { name: '读取已保存散点', exact: true }).click()
  await expect(page.locator('.js-plotly-plot')).toBeVisible()
  await expect(page.getByRole('button', { name: '作图数据导出', exact: true })).toBeEnabled()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('feature-distance embedding exports distances and reloads a read-only figure', async ({
  page,
}) => {
  test.setTimeout(120000)
  await importAnalysis(page, '特征距离嵌入')
  await module(page, '特征距离嵌入')
  await page.getByLabel('距离嵌入特征ID', { exact: true }).fill('f0,f1,f2,f3')
  await page.getByLabel('特征嵌入距离', { exact: true }).selectOption('euclidean')
  await page.getByRole('button', { name: '生成特征距离嵌入', exact: true }).click()
  await expect(page.locator('.js-plotly-plot')).toBeVisible({ timeout: 60000 })
  await expect(page.getByRole('button', { name: '作图数据导出', exact: true })).toBeEnabled()
  await page.getByRole('button', { name: '作图数据导出', exact: true }).click()
  const download = finishExport(page, 'CSV 导出', '下载归档')
  expect((await download).suggestedFilename()).toMatch(/\.zip$/)
  await page.getByRole('button', { name: '保存项目', exact: true }).click()
  await expect(page.locator('.save-state').filter({ hasText: /^已保存$/ })).toBeVisible()
  await page.getByRole('button', { name: '关闭项目', exact: true }).click()
  await page.getByRole('link', { name: 'scMM 项目首页', exact: true }).click()
  await page
    .getByRole('row')
    .filter({ hasText: '特征距离嵌入' })
    .getByRole('button', { name: '打开项目 →' })
    .click()
  await expect(page.getByRole('heading', { name: '预处理', exact: true })).toBeVisible()
  await navigate(page, '/analysis')
  await module(page, '特征距离嵌入')
  await expect(page.getByLabel('距离嵌入特征ID', { exact: true })).toHaveValue('f0\nf1\nf2\nf3')
  await page.getByRole('button', { name: '读取已保存特征距离嵌入', exact: true }).click()
  await expect(page.locator('.js-plotly-plot')).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('acquisition stability requires explicit choices and persists full tables', async ({
  page,
}) => {
  await importAnalysis(page, '采集稳定性')
  await module(page, '采集稳定性 QC')
  const generate = page.getByRole('button', { name: '生成采集稳定性 QC', exact: true })
  await expect(generate).toBeDisabled()
  await page.getByLabel('稳定性参考特征', { exact: true }).selectOption('f0')
  await page.getByLabel('稳定性来源列', { exact: true }).selectOption('sample')
  await page.getByLabel('稳定性坐标含义', { exact: true }).selectOption('stored_order')
  await page.getByLabel('稳定性窗口数', { exact: true }).fill('4')
  await generate.click()
  await expect(page.locator('.js-plotly-plot')).toBeVisible()
  await expect(page.getByText(/坐标含义：当前存储顺序/)).toBeVisible()
  await page.getByRole('button', { name: '作图数据导出', exact: true }).click()
  const download = finishExport(page, 'CSV 导出', '下载归档')
  expect((await download).suggestedFilename()).toMatch(/\.zip$/)
  await page.getByRole('button', { name: '保存项目', exact: true }).click()
  await expect(page.locator('.save-state').filter({ hasText: /^已保存$/ })).toBeVisible()
  await page.getByRole('button', { name: '关闭项目', exact: true }).click()
  await page.getByRole('link', { name: 'scMM 项目首页', exact: true }).click()
  await page
    .getByRole('row')
    .filter({ hasText: '采集稳定性' })
    .getByRole('button', { name: '打开项目 →' })
    .click()
  await expect(page.getByRole('heading', { name: '预处理', exact: true })).toBeVisible()
  await navigate(page, '/analysis')
  await module(page, '采集稳定性 QC')
  await expect(page.getByLabel('稳定性坐标含义', { exact: true })).toHaveValue('stored_order')
  await page.getByRole('button', { name: '读取已保存采集稳定性 QC', exact: true }).click()
  await expect(page.locator('.js-plotly-plot')).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('explicit model parameters reach training and persist display settings', async ({ page }) => {
  await importAnalysis(page, '模型高级参数')
  await module(page, '监督与 SHAP')
  await page.getByLabel('label_key', { exact: true }).selectOption('group')
  await page.getByLabel('验证方式', { exact: true }).selectOption('cell')
  await page.getByText('监督高级参数', { exact: true }).click()
  await page.getByLabel('logistic C', { exact: true }).fill('0.25')
  await page.getByLabel('cv', { exact: true }).fill('2')
  const request = page.waitForRequest(
    (r) => r.url().endsWith('/analysis/operation') && r.postDataJSON()?.operation === 'train',
  )
  await page.getByRole('button', { name: '训练并验证', exact: true }).click()
  expect((await request).postDataJSON().options.model_params.C).toBe(0.25)
  await expect(page.getByRole('button', { name: '读取监督诊断', exact: true })).toBeVisible()
  await page.getByLabel('SHAP 显示特征数', { exact: true }).fill('7')
  await page.getByLabel('model', { exact: true }).selectOption('random_forest')
  await page.getByLabel('random_forest n_estimators', { exact: true }).fill('7')
  await page.getByLabel('random_forest min_samples_leaf', { exact: true }).fill('0.1')
  await navigate(page, '/results')
  await navigate(page, '/analysis')
  await expect(page.getByLabel('random_forest n_estimators', { exact: true })).toHaveValue('7')
  await expect(page.getByLabel('SHAP 显示特征数', { exact: true })).toHaveValue('7')
  await page.getByRole('button', { name: '保存项目', exact: true }).click()
  await expect(page.locator('.save-state').filter({ hasText: /^已保存$/ })).toBeVisible()
  await page.getByRole('button', { name: '关闭项目', exact: true }).click()
  await page.getByRole('link', { name: 'scMM 项目首页', exact: true }).click()
  await page
    .getByRole('row')
    .filter({ hasText: '模型高级参数' })
    .getByRole('button', { name: '打开项目 →' })
    .click()
  await expect(page.getByRole('heading', { name: '预处理', exact: true })).toBeVisible()
  await navigate(page, '/analysis')
  await module(page, '监督与 SHAP')
  await page.getByText('监督高级参数', { exact: true }).click()
  await expect(page.getByLabel('random_forest min_samples_leaf', { exact: true })).toHaveValue(
    '0.1',
  )
  await expect(page.getByLabel('SHAP 显示特征数', { exact: true })).toHaveValue('7')
})

test('image exports show backend stale-source rejection without a download', async ({ page }) => {
  await importAnalysis(page, '图像来源失效')
  await page.getByRole('button', { name: '运行降维', exact: true }).click()
  await expect(page.locator('.js-plotly-plot')).toBeVisible()
  let downloads = 0
  page.on('download', () => downloads++)
  await page.route('**/workspace/figures/check', async (route) => {
    expect(route.request().postDataJSON().metadata.dataset_token).toHaveLength(2)
    await route.fulfill({
      status: 400,
      json: { error: { message: '图形已过期，请基于当前数据重新绘图。' } },
    })
  })
  await openImageExport(page, page.getByRole('button', { name: '图片导出', exact: true }))
  await page
    .getByRole('dialog', { name: '图片导出' })
    .getByRole('button', { name: '下载图片', exact: true })
    .click()
  await expect(page.getByRole('alert')).toContainText('图形已过期，请基于当前数据重新绘图。')
  expect(downloads).toBe(0)
})

test('named Palantir and window results retain exact sources through save and reload', async ({
  page,
}) => {
  test.setTimeout(90000)
  await importAnalysis(page, '命名时间结果', 'time.h5ad')
  await page.getByLabel('n_components', { exact: true }).fill('3')
  await page.getByRole('button', { name: '运行降维', exact: true }).click()
  await expect(page.getByLabel('查看嵌入', { exact: true })).toHaveValue('X_pca')
  await module(page, '伪时间与轨迹')
  let calculations = 0
  page.on('request', (request) => {
    if (request.url().endsWith('/analysis/time') && request.method() === 'POST') calculations++
  })
  await expect(page.getByRole('button', { name: '计算并应用时间结果', exact: true })).toBeDisabled()
  await page.getByLabel('时间结果输出键', { exact: true }).fill('pal_browser')
  await page.getByLabel('根点细胞 ID', { exact: true }).fill('c3')
  await page.getByLabel('Palantir 输入表示', { exact: true }).selectOption('X')
  await page.getByLabel('终末细胞 ID', { exact: true }).fill('c39')
  await page.getByLabel('扩散成分数', { exact: true }).fill('3')
  await page.getByLabel('Palantir 近邻数', { exact: true }).fill('10')
  await page.getByLabel('路标数量', { exact: true }).fill('12')
  await page.getByRole('button', { name: '计算并应用时间结果', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: '结果 pal_browser 的生效参数', exact: true }),
  ).toBeVisible()
  await page.getByLabel('时间图绘图坐标', { exact: true }).selectOption('X_pca')
  await page.getByRole('button', { name: '绘制时间结果', exact: true }).click()
  await expect(page.getByText('图来源结果：pal_browser', { exact: true })).toBeVisible()
  await page.getByLabel('时间分析方法', { exact: true }).selectOption('trajectory')
  await page.getByLabel('时间结果输出键', { exact: true }).fill('path_browser')
  await page.getByLabel('轨迹坐标', { exact: true }).selectOption('X_pca')
  await page.getByLabel('轨迹时间列', { exact: true }).selectOption('pal_browser_pseudotime')
  await page.getByLabel('轨迹时间含义', { exact: true }).selectOption('pseudotime')
  await expect(page.getByLabel('轨迹时间单位', { exact: true })).toHaveValue('unitless')
  await page.getByLabel('轨迹分支概率', { exact: true }).selectOption('pal_browser_branch_probs')
  await page.getByLabel('时间窗口细胞数', { exact: true }).fill('16')
  await page.getByLabel('窗口步长细胞数', { exact: true }).fill('8')
  await page.getByRole('button', { name: '计算并应用时间结果', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: '结果 path_browser 的生效参数', exact: true }),
  ).toBeVisible()
  await page.getByRole('button', { name: '绘制时间结果', exact: true }).click()
  await expect(page.getByText('图来源结果：path_browser', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '下载完整时间结果 ZIP', exact: true }).click()
  const download = finishExport(page, 'CSV 导出', '下载归档')
  expect((await download).suggestedFilename()).toBe('scmm-time-result.zip')
  expect(calculations).toBe(2)
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true)
  await page.getByRole('button', { name: '保存项目', exact: true }).click()
  await expect(page.locator('.save-state').filter({ hasText: /^已保存$/ })).toBeVisible()
  await page.getByRole('button', { name: '关闭项目', exact: true }).click()
  await page.getByRole('link', { name: 'scMM 项目首页', exact: true }).click()
  await page
    .getByRole('row')
    .filter({ hasText: '命名时间结果' })
    .getByRole('button', { name: '打开项目 →' })
    .click()
  await expect(page.getByRole('heading', { name: '预处理', exact: true })).toBeVisible()
  await navigate(page, '/analysis')
  await module(page, '伪时间与轨迹')
  await expect(page.getByLabel('选择命名时间结果', { exact: true })).toHaveValue('path_browser')
  await page.getByRole('button', { name: '读取已保存时间图', exact: true }).click()
  await expect(page.getByText('图来源结果：path_browser', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '读取时间结果表', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: '结果 path_browser 的生效参数', exact: true }),
  ).toBeVisible()
  expect(calculations).toBe(2)
})

test('window velocity uses explicit time and retains stored results after reload', async ({
  page,
}) => {
  await importAnalysis(page, '窗口速度结果', 'time.h5ad')
  await module(page, '伪时间与轨迹')
  await page.getByLabel('时间分析方法', { exact: true }).selectOption('velocity')
  await expect(page.getByLabel('轨迹坐标', { exact: true })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '计算并应用时间结果', exact: true })).toBeDisabled()
  await page.getByLabel('时间结果输出键', { exact: true }).fill('speed_browser')
  await page.getByLabel('轨迹时间列', { exact: true }).selectOption('time')
  await page.getByLabel('轨迹时间含义', { exact: true }).selectOption('normalized_time')
  await expect(page.getByLabel('轨迹时间单位', { exact: true })).toHaveValue('unitless')
  await page.getByLabel('时间窗口细胞数', { exact: true }).fill('8')
  await page.getByLabel('窗口步长细胞数', { exact: true }).fill('4')
  await page.getByRole('button', { name: '计算并应用时间结果', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: '结果 speed_browser 的生效参数', exact: true }),
  ).toBeVisible()
  await page.getByRole('button', { name: '绘制时间结果', exact: true }).click()
  await expect(page.getByText('图来源结果：speed_browser', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '下载完整时间结果 ZIP', exact: true }).click()
  const download = finishExport(page, 'CSV 导出', '下载归档')
  expect((await download).suggestedFilename()).toBe('scmm-time-result.zip')
  await page.getByRole('button', { name: '保存项目', exact: true }).click()
  await expect(page.locator('.save-state').filter({ hasText: /^已保存$/ })).toBeVisible()
  await page.reload()
  await page.getByRole('button', { name: '读取时间结果表', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: '结果 speed_browser 的生效参数', exact: true }),
  ).toBeVisible()
  await page.getByRole('button', { name: '读取已保存时间图', exact: true }).click()
  await expect(page.getByText('图来源结果：speed_browser', { exact: true })).toBeVisible()
})

test('named trends keep exact features and display scaling independent through reload', async ({
  page,
}) => {
  await importAnalysis(page, '命名趋势结果', 'time.h5ad')
  await module(page, '伪时间与轨迹')
  await page.getByLabel('时间分析方法', { exact: true }).selectOption('trends')
  await page.getByLabel('时间结果输出键', { exact: true }).fill('trend_browser')
  await expect(page.getByRole('button', { name: '计算并应用时间结果', exact: true })).toBeDisabled()
  await page.getByLabel('轨迹时间列', { exact: true }).selectOption('time')
  await page.getByLabel('轨迹时间含义', { exact: true }).selectOption('normalized_time')
  await page.getByLabel('趋势特征 ID', { exact: true }).fill('f5\nf2\nf0')
  await page.getByLabel('趋势名称来源', { exact: true }).selectOption('mz')
  await page.getByLabel('趋势窗口统计', { exact: true }).selectOption('mean')
  await page.getByLabel('时间窗口细胞数', { exact: true }).fill('8')
  await page.getByLabel('窗口步长细胞数', { exact: true }).fill('4')
  let calculations = 0
  page.on('request', (r) => {
    if (r.url().endsWith('/analysis/time') && r.method() === 'POST') calculations++
  })
  await page.getByRole('button', { name: '计算并应用时间结果', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: '结果 trend_browser 的生效参数', exact: true }),
  ).toBeVisible()
  await page.getByText('趋势显示设置', { exact: true }).click()
  await page.getByLabel('趋势显示特征数', { exact: true }).fill('2')
  await page.getByLabel('趋势显示行标准分', { exact: true }).uncheck()
  const plotting = page.waitForResponse(
    (r) => r.url().endsWith('/analysis/plot') && r.request().method() === 'POST',
  )
  await page.getByRole('button', { name: '绘制时间结果', exact: true }).click()
  const body = (await (await plotting).json()).value
  expect(body.layout.meta.trend_display_standardize).toBe(false)
  expect(body.layout.meta.trend_display_feature_ids).toHaveLength(2)
  expect(body.layout.meta.export_tables['statistics']).toContain('f5')
  expect(body.layout.meta.export_tables['trends']).toContain('f0')
  await expect(page.getByText('图来源结果：trend_browser', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '下载完整时间结果 ZIP', exact: true }).click()
  const download = finishExport(page, 'CSV 导出', '下载归档')
  expect((await download).suggestedFilename()).toBe('scmm-time-result.zip')
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true)
  await page.getByRole('button', { name: '保存项目', exact: true }).click()
  await expect(page.locator('.save-state').filter({ hasText: /^已保存$/ })).toBeVisible()
  await page.reload()
  await expect(page.getByLabel('趋势特征 ID', { exact: true })).toHaveValue('f5\nf2\nf0')
  await expect(page.getByLabel('趋势显示行标准分', { exact: true })).not.toBeChecked()
  await page.getByRole('button', { name: '读取已保存时间图', exact: true }).click()
  await expect(page.getByText('图来源结果：trend_browser', { exact: true })).toBeVisible()
  expect(calculations).toBe(1)
})

test('trend clusters bind their source and retain full curves and groups after reload', async ({
  page,
}) => {
  await importAnalysis(page, '趋势聚类结果', 'time.h5ad')
  await module(page, '伪时间与轨迹')
  await page.getByLabel('时间分析方法', { exact: true }).selectOption('trends')
  await page.getByLabel('时间结果输出键', { exact: true }).fill('trend_input')
  await page.getByLabel('轨迹时间列', { exact: true }).selectOption('time')
  await page.getByLabel('轨迹时间含义', { exact: true }).selectOption('normalized_time')
  await page.getByLabel('时间窗口细胞数', { exact: true }).fill('8')
  await page.getByLabel('窗口步长细胞数', { exact: true }).fill('4')
  await page.getByRole('button', { name: '计算并应用时间结果', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: '结果 trend_input 的生效参数', exact: true }),
  ).toBeVisible()
  await page.getByLabel('时间分析方法', { exact: true }).selectOption('trend_clusters')
  await expect(page.getByRole('button', { name: '计算并应用时间结果', exact: true })).toBeDisabled()
  await page.getByLabel('时间结果输出键', { exact: true }).fill('groups_browser')
  await page.getByLabel('聚类来源趋势', { exact: true }).selectOption('trend_input')
  await page.getByLabel('趋势聚类方法', { exact: true }).selectOption('agglomerative')
  await page.getByLabel('趋势聚类距离', { exact: true }).selectOption('euclidean')
  await page.getByLabel('趋势簇数', { exact: true }).fill('2')
  await page.getByLabel('趋势排名前 N 项', { exact: true }).fill('3')
  let calculations = 0
  page.on('request', (r) => {
    if (r.url().endsWith('/analysis/time') && r.method() === 'POST') calculations++
  })
  await page.getByRole('button', { name: '计算并应用时间结果', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: '结果 groups_browser 的生效参数', exact: true }),
  ).toBeVisible()
  const plotting = page.waitForResponse(
    (r) => r.url().endsWith('/analysis/plot') && r.request().method() === 'POST',
  )
  await page.getByRole('button', { name: '绘制时间结果', exact: true }).click()
  const body = (await (await plotting).json()).value
  expect(body.layout.meta.trend_cluster_parent).toBe('trend_input')
  expect(body.layout.meta.trend_cluster_groups).toHaveLength(2)
  expect(body.layout.meta.export_tables['features']).toContain('cluster')
  expect(body.layout.meta.export_tables['curves']).toContain('normalized')
  expect(body.layout.meta.export_tables['distances']).toContain('source_id')
  await expect(page.getByText('图来源结果：groups_browser', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '下载完整时间结果 ZIP', exact: true }).click()
  const download = finishExport(page, 'CSV 导出', '下载归档')
  expect((await download).suggestedFilename()).toBe('scmm-time-result.zip')
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    .toBe(true)
  await page.getByRole('button', { name: '保存项目', exact: true }).click()
  await expect(page.locator('.save-state').filter({ hasText: /^已保存$/ })).toBeVisible()
  await page.reload()
  await expect(page.getByLabel('聚类来源趋势', { exact: true })).toHaveValue('trend_input')
  await page.getByRole('button', { name: '读取已保存时间图', exact: true }).click()
  await expect(page.getByText('图来源结果：groups_browser', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: '读取时间结果表', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: '结果 groups_browser 的生效参数', exact: true }),
  ).toBeVisible()
  expect(calculations).toBe(1)
})

test('occupied embedding names block rerun and retain the previous embedding', async ({ page }) => {
  await importAnalysis(page, '结果名保护')
  await page.getByRole('button', { name: '运行降维', exact: true }).click()
  await expect(page.getByRole('button', { name: '运行降维', exact: true })).toBeDisabled()
  await expect(
    page.getByText('结果名称 X_pca 已占用，请换一个名称；旧结果保留。', { exact: true }),
  ).toBeVisible()
  await page.getByLabel('store_key', { exact: true }).fill('X_second')
  await expect(page.getByRole('button', { name: '运行降维', exact: true })).toBeEnabled()
  await expect(page.getByLabel('查看嵌入', { exact: true })).toHaveValue('X_pca')
})

test(`supervised results focus one diagnostic in the first view at 1920×1080`, async ({ page }) => {
  await importAnalysis(page, '监督结果优先')
  await page.getByRole('button', { name: '取消固定参数区', exact: true }).first().click()
  await module(page, '监督与 SHAP')
  await page.getByLabel('验证方式', { exact: true }).selectOption('cell')
  await page.getByLabel('cv', { exact: true }).fill('2')
  let calculations = 0
  page.on('request', (r) => {
    if (r.url().endsWith('/analysis/operation') && r.method() === 'POST') calculations++
  })
  await page.getByRole('button', { name: '训练并验证', exact: true }).click()
  const plot = page.locator('#supervised-results .js-plotly-plot')
  await expect(plot).toHaveCount(1)
  await expect(page.getByLabel('model', { exact: true })).not.toBeVisible()
  await expect(plot.locator('.main-svg').first()).toBeVisible()
  await expect
    .poll(() =>
      plot.evaluate((el) => {
        const range = (el as HTMLElement & { _fullLayout: { xaxis: { range: number[] } } })
          ._fullLayout.xaxis.range
        return range[1]! - range[0]!
      }),
    )
    .toBeLessThanOrEqual(1.2)
  await expect
    .poll(async () => {
      const box = await plot.boundingBox()
      return !!box && Math.min(1080, box.y + box.height) - Math.max(80, box.y) >= box.height * 0.6
    })
    .toBe(true)
  await page.screenshot({ path: test.info().outputPath(`supervised-first-1920.png`) })
  await page
    .getByRole('group', { name: '监督诊断图', exact: true })
    .getByRole('button', { name: '混淆矩阵', exact: true })
    .click()
  await expect(page.getByLabel('图文件名：confusion', { exact: true })).toBeAttached()
  await expect(plot.locator('.gtitle')).toHaveText('Held-out confusion matrix')
  await expect(plot).toHaveCount(1)
  expect(calculations).toBe(1)
  await page.getByRole('button', { name: '新建训练', exact: true }).click()
  await expect(page.getByLabel('model', { exact: true })).toBeVisible()
})

test('maintenance restores same-name controls to the correct lazily mounted panels', async ({
  page,
}) => {
  await importAnalysis(page, '面板草稿按归属恢复')
  const workspace = await page.evaluate(() => sessionStorage.getItem('scmm-workspace')!)
  const state = await (
    await page.request.get('/api/v1/workspace', { headers: { 'X-SCMM-Workspace': workspace } })
  ).json()
  await page.route('**/workspace/maintenance/draft', (route) =>
    route.fulfill({
      json: {
        project_path: state.project.path,
        route: '/analysis',
        forms: {
          '/analysis': [
            { key: 'analysis/embedding::random_state#0', value: '17', checked: false },
            { key: 'analysis/supervised::random_state#0', value: '83', checked: false },
          ],
        },
      },
    }),
  )
  await page.reload()
  const seed = page.getByLabel('random_state', { exact: true }).filter({ visible: true })
  await expect(seed).toHaveValue('17')
  await module(page, '监督与 SHAP')
  await expect(seed).toHaveValue('83')
  await seed.fill('99')
  await module(page, '降维')
  await expect(seed).toHaveValue('17')
  await module(page, '监督与 SHAP')
  await expect(seed).toHaveValue('99')
})

test('analysis restores its last panel and display settings after KeepAlive eviction', async ({
  page,
}) => {
  await importAnalysis(page, '保活淘汰后恢复分析')
  await module(page, '热图')
  const panel = page.locator('[data-scmm-draft-owner="analysis/heatmap"]')
  const features = panel.getByLabel('特征编号（换行或逗号分隔）')
  await features.fill('f5\nf2')
  await panel.evaluate((node) => node.setAttribute('data-before-eviction', 'yes'))
  for (const path of [
    '/preprocess',
    '/data-check',
    '/data-editor',
    '/statistics',
    '/samples',
    '/raw',
    '/extraction',
    '/cell-extraction',
  ])
    await navigate(page, path)
  await navigate(page, '/analysis')
  await expect(features).toBeVisible()
  await expect(features).toHaveValue('f5\nf2')
  await expect(panel).not.toHaveAttribute('data-before-eviction', 'yes')
})

test('unchanged split layer controls in a restored draft preserve the shared layer', async ({
  page,
}) => {
  await importAnalysis(page, '相同草稿值保留共用数据层')
  await page.route(/\/api\/v1\/workspace\/analysis$/, async (route) => {
    const response = await route.fetch()
    const value = await response.json()
    await route.fulfill({
      response,
      json: {
        ...value,
        layers: ['shared'],
        settings: {
          ...value.settings,
          diff: { ...value.settings?.diff, layer: 'shared', effect_layer: null, test_layer: null },
        },
      },
    })
  })
  await page.reload()
  await module(page, '差异与 Marker')
  const panel = page.locator('[data-scmm-draft-owner="analysis/differential"]')
  const layer = panel.getByLabel('layer', { exact: true })
  await expect(layer).toHaveValue('shared')
  const fields = await panel.locator('select').evaluateAll((selects) =>
    selects
      .filter((field) =>
        /^(效应量输入|检验输入)/.test(field.closest('label')?.textContent?.trim() ?? ''),
      )
      .map((field) => ({
        key: 'analysis/differential::' + field.closest('label')?.textContent?.trim() + '#0',
        value: (field as HTMLSelectElement).value,
        checked: false,
      })),
  )
  expect(fields).toHaveLength(2)
  const workspace = await page.evaluate(() => sessionStorage.getItem('scmm-workspace')!)
  const state = await (
    await page.request.get('/api/v1/workspace', { headers: { 'X-SCMM-Workspace': workspace } })
  ).json()
  await page.route('**/workspace/maintenance/draft', (route) =>
    route.fulfill({
      json: {
        project_path: state.project.path,
        route: '/analysis',
        views: { analysis: { tab: 'differential' } },
        forms: {
          '/analysis': [
            ...fields,
            { key: 'analysis/differential::differential_method#0', value: 'welch', checked: false },
          ],
        },
      },
    }),
  )
  await page.reload()
  await expect(panel.getByLabel('differential_method', { exact: true })).toHaveValue('welch')
  await expect(layer).toHaveValue('shared')
})
