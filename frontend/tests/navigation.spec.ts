import { navigate, test, expect, preprocessingStep } from './fixtures'
import { createProject } from './support/project'

test.use({ viewport: { width: 1920, height: 1080 } })

test('continuous extraction and statistics steps guard missing quantitative data', async ({
  page,
}) => {
  const errors: string[] = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto('/')
  await page.getByLabel('项目名称', { exact: true }).fill('步骤切换验收')
  await page.getByRole('button', { name: '创建并添加样本' }).click()
  const navigation = page.getByRole('navigation', { name: '步骤切换', exact: true })
  await expect(navigation.getByRole('button', { name: /上一步：选择数据来源/ })).toBeEnabled()
  await navigation.getByRole('button', { name: /下一步：预览/ }).click()
  await expect(page).toHaveURL(/\/raw$/)
  await navigation.getByRole('button', { name: /下一步：提取/ }).click()
  await expect(page).toHaveURL(/\/extraction$/)
  await navigation.getByRole('button', { name: /下一步：选择统计分析数据/ }).click()
  await expect(page).toHaveURL(/\/statistics$/)
  await expect(navigation.getByRole('button', { name: /下一步：数据检查/ })).toBeDisabled()
  await expect(navigation.getByText(/请先审核纳入提取结果/)).toBeVisible()
  await navigate(page, '/extraction')
  await navigation.getByRole('button', { name: /上一步：预览/ }).click()
  await navigation.getByRole('button', { name: /上一步：添加原始文件/ }).click()
  await page.getByRole('button', { name: '导入 H5AD 数据', exact: true }).click()
  await page.getByLabel('服务器存储', { exact: true }).selectOption('Results')
  await page.getByRole('button', { name: /^▤ analysis.h5ad/ }).click()
  await page.getByRole('button', { name: '检查所选结果', exact: true }).click()
  await page.getByRole('button', { name: '导入并替换当前数据', exact: true }).click()
  await expect(page.getByRole('heading', { name: '结果与样本关联' })).toBeVisible()
  for (const target of [
    'raw',
    'extraction',
    'statistics',
    'data-check',
    'data-editor',
    'preprocess',
    'analysis',
    'results',
  ]) {
    await navigation.getByRole('button', { name: /下一步：/ }).click()
    await expect(page).toHaveURL(new RegExp(`/${target}$`))
    await expect(page.getByRole('alert')).toHaveCount(0)
  }
  await expect(navigation.getByRole('button', { name: /下一步：/ })).toHaveCount(0)
  await navigate(page, '/analysis')
  for (const target of ['preprocess', 'data-editor', 'data-check', 'statistics', 'projects']) {
    await navigation.getByRole('button', { name: /上一步：/ }).click()
    await expect(page).toHaveURL(new RegExp(`/${target}$`))
  }
  await expect(navigation).toHaveCount(0)
  expect(errors).toEqual([])
})

test('three independent modules expose their own inputs and remain usable on the desktop', async ({
  page,
}) => {
  await page.goto('/')
  const directory = page.locator('.module-catalog')
  await expect(directory).toHaveCount(0)
  await page.screenshot({ path: test.info().outputPath('module-directory-desktop.png') })
  const modules = page.getByRole('navigation', { name: '工作流程', exact: true })
  for (const [name, path] of [
    ['细胞提取', '/cell-extraction'],
    ['候选与关系审核', '/annotation'],
    ['统计分析', '/statistics'],
  ]) {
    await navigate(page, path!)
    await expect(page).toHaveURL(new RegExp(`${path}$`))
    await expect(page.getByRole('heading', { name: name!, exact: true })).toBeVisible()
    await expect(page.getByRole('region', { name: '板块数据导入与导出' })).toContainText(
      '创建或打开项目',
    )
  }
  await expect(modules.getByRole('button', { name: /细胞提取/ })).toBeVisible()
  await expect(modules.getByRole('button', { name: /特征注释/ })).toBeVisible()
  await expect(modules.getByRole('button', { name: /统计分析/ })).toBeVisible()
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1),
  ).toBeTruthy()
  await page.getByRole('link', { name: 'scMM 项目首页', exact: true }).click()
  await expect(directory).toHaveCount(0)
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1))
    .toBe(true)
  await page.screenshot({ path: test.info().outputPath('module-navigation-desktop.png') })
})

test('statistics imports an external sample matrix directly and exports a portable package', async ({
  page,
}) => {
  await page.goto('/')
  await page.getByLabel('项目名称', { exact: true }).fill('独立统计入口')
  await page.getByLabel('已有数据').selectOption('matrix')
  await page.getByRole('button', { name: '创建并导入矩阵' }).click()
  await expect(page).toHaveURL(/\/statistics\?import=matrix_csv/)
  const exchange = page.getByRole('region', { name: '板块数据导入与导出' })
  await exchange.getByLabel('板块导入格式').selectOption('matrix_csv')
  await exchange.getByLabel('观测单位').selectOption('sample')
  await exchange.getByLabel('板块数据文件').setInputFiles({
    name: 'samples.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from(
      'Sample,Class,150.0,151.003355\ns1,A,10,2\ns2,A,12,3\ns3,B,25,5\ns4,B,28,6\n',
    ),
  })
  await exchange.getByRole('button', { name: '检查导入内容' }).click()
  await expect(exchange.getByRole('status')).toContainText('分组示例 A、B')
  await exchange.getByRole('button', { name: /应用导入|导入并替换全部数据来源/ }).click()
  await expect(exchange).toContainText('4 个样本')
  await expect(exchange).toContainText('2 个特征')
  const download = page.waitForEvent('download')
  await exchange.getByRole('button', { name: '导出本板块数据' }).click()
  expect((await download).suggestedFilename()).toMatch(/scmm-exchange\.zip$/)
  await navigate(page, '/preprocess?step=normalize')
  await expect(preprocessingStep(page, 'normalize')).toHaveAttribute('aria-pressed', 'true')
  await navigate(page, '/preprocess?step=filter')
  await expect(preprocessingStep(page, 'filter')).toHaveAttribute('aria-pressed', 'true')
  await expect(page.getByRole('heading', { name: '预处理', exact: true })).toBeVisible()
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('feature-only annotation import cannot enable quantitative statistics', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('项目名称', { exact: true }).fill('独立特征输入')
  await page.getByRole('button', { name: '创建并添加样本' }).click()
  await navigate(page, '/annotation')
  const exchange = page.getByRole('region', { name: '板块数据导入与导出' })
  await exchange.getByRole('button', { name: '导入外部数据' }).click()
  await exchange.getByLabel('板块导入格式').selectOption('feature_csv')
  await exchange.getByLabel('板块数据文件').setInputFiles({
    name: 'features.csv',
    mimeType: 'text/csv',
    buffer: Buffer.from('feature_id,mz\nf1,150\nf2,151.003355\n'),
  })
  await exchange.getByRole('button', { name: '检查导入内容' }).click()
  await exchange.getByRole('button', { name: /应用导入|导入并替换全部数据来源/ }).click()
  await expect(exchange).toContainText('独立特征表可用于注释')
  await navigate(page, '/statistics')
  await expect(page.locator('#matrix-required')).toBeVisible()
  await expect(page.getByRole('button', { name: '数据检查', exact: true })).toBeDisabled()
  await expect(page.getByRole('alert')).toHaveCount(0)
  const stats: string[] = []
  page.on('request', (request) => {
    if (request.url().endsWith('/api/v1/workspace/analysis')) stats.push(request.url())
  })
  await navigate(page, '/results')
  await expect(page.getByRole('button', { name: '下载 上次保存快照', exact: true })).toBeVisible()
  await expect(page.getByRole('button', { name: /^下载 当前定量矩阵/ })).toHaveCount(0)
  await expect(page.getByRole('button', { name: '导出当前 H5AD（不覆盖）' })).toBeEnabled()
  await expect(page.getByRole('alert')).toHaveCount(0)
  expect(stats).toEqual([])
})

test('mass spectrum controls preserve source values while changing display and viewport', async ({
  page,
}) => {
  await page.goto('/')
  await page.getByLabel('项目名称', { exact: true }).fill('统一谱图工具')
  await page.getByRole('button', { name: '创建并添加样本' }).click()
  await page.getByRole('button', { name: '＋ 添加原始文件' }).click()
  await page.getByRole('button', { name: /extract.mzML/ }).click()
  await page.getByRole('button', { name: '添加 1 个文件', exact: true }).click()
  await page.getByRole('link', { name: /预览/ }).click()
  await page.getByRole('button', { name: '打开原始文件', exact: true }).click()
  await page.getByRole('button', { name: '单扫描', exact: true }).click()
  await page.getByRole('button', { name: '更新图形', exact: true }).click()
  const plot = page.locator('.mass-spectrum-shell')
  const graph = plot.locator('.js-plotly-plot')
  await expect(graph).toBeVisible()
  const source = await graph.evaluate((el) =>
    JSON.stringify(
      (el as HTMLElement & { layout: { meta: { export_tables: unknown } } }).layout.meta
        .export_tables,
    ),
  )
  await plot.getByLabel('谱图强度显示').selectOption({ label: '相对丰度（基峰 100%）' })
  await expect
    .poll(() =>
      graph.evaluate((el) =>
        Math.max(...(el as HTMLElement & { data: { y: number[] }[] }).data[0]!.y),
      ),
    )
    .toBe(100)
  expect(
    await graph.evaluate((el) =>
      JSON.stringify(
        (el as HTMLElement & { layout: { meta: { export_tables: unknown } } }).layout.meta
          .export_tables,
      ),
    ),
  ).toBe(source)
  await plot
    .locator('summary')
    .filter({ hasText: /^峰顶标注$/ })
    .click()
  await expect
    .poll(() =>
      graph.evaluate((el) =>
        (
          el as HTMLElement & { layout: { annotations: { text: string }[] } }
        ).layout.annotations.some((item) => item.text === '150.0000'),
      ),
    )
    .toBe(true)
  const before = await graph.evaluate(
    (el) => (el as HTMLElement & { layout: { yaxis: { range: number[] } } }).layout.yaxis.range[1],
  )
  await plot.getByRole('button', { name: '纵轴放大', exact: true }).click()
  await expect
    .poll(() =>
      graph.evaluate(
        (el) =>
          (el as HTMLElement & { layout: { yaxis: { range: number[] } } }).layout.yaxis.range[1],
      ),
    )
    .toBeLessThan(before!)
  await plot.getByRole('button', { name: '恢复全谱', exact: true }).click()
  await expect
    .poll(() =>
      graph.evaluate(
        (el) =>
          (el as HTMLElement & { layout: { xaxis: { autorange: boolean } } }).layout.xaxis
            .autorange,
      ),
    )
    .toBe(true)
  await expect(page.getByRole('alert')).toHaveCount(0)
})

test('each workflow page restores its own scroll and first visits start at top', async ({
  page,
}) => {
  await page.goto('/')
  await page.getByLabel('项目名称', { exact: true }).fill('逐页滚动')
  await page.getByRole('button', { name: '创建并添加样本' }).click()
  await page.getByRole('button', { name: '＋ 添加原始文件' }).click()
  await page.getByRole('button', { name: /extract.mzML/ }).click()
  await page.getByRole('button', { name: '添加 1 个文件', exact: true }).click()
  await page.getByRole('link', { name: /预览/ }).click()
  await expect(page.getByRole('heading', { name: '预览', exact: true })).toBeVisible()
  await page.getByRole('button', { name: '打开原始文件', exact: true }).click()
  await expect(page.locator('.js-plotly-plot').first()).toBeVisible()
  await page.getByRole('button', { name: '展开全部参数', exact: true }).click()
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollHeight - innerHeight))
    .toBeGreaterThan(100)
  await page.evaluate(
    () =>
      new Promise<void>((resolve) =>
        requestAnimationFrame(() =>
          requestAnimationFrame(() => {
            window.scrollTo(0, 400)
            resolve()
          }),
        ),
      ),
  )
  await expect.poll(() => page.evaluate(() => scrollY)).toBeGreaterThan(100)
  const rawPosition = await page.evaluate(() => scrollY)
  // DOM clicks avoid Playwright first scrolling the sidebar link into view.
  await page
    .locator('.sidebar a[href="/extraction"]')
    .evaluate((el: HTMLAnchorElement) => el.click())
  await expect.poll(() => page.evaluate(() => scrollY)).toBe(0)
  await page.getByRole('link', { name: /预览/ }).evaluate((el: HTMLAnchorElement) => el.click())
  await expect.poll(() => page.evaluate(() => scrollY)).toBe(rawPosition)
})

test('project drafts survive workspace refresh and saving does not apply them', async ({
  page,
}) => {
  await page.goto('/')
  await page.getByLabel('项目名称', { exact: true }).fill('草稿状态')
  await page.getByRole('button', { name: '创建并添加样本' }).click()
  await page
    .locator('summary')
    .filter({ hasText: /项目信息 · 草稿状态/ })
    .click()
  await page.getByLabel('项目备注', { exact: true }).fill('尚未应用的说明')
  await expect(page.locator('.draft-state')).toContainText('项目信息')
  await page.getByRole('button', { name: '保存项目', exact: true }).click()
  await expect(page.getByLabel('项目备注', { exact: true })).toHaveValue('尚未应用的说明')
  await expect(page.locator('.draft-state')).toContainText('项目信息')
  await expect(page.locator('.save-state')).toHaveText('已保存')
  await page.getByRole('button', { name: '应用项目信息', exact: true }).click()
  await expect(page.locator('.save-state')).toHaveText('已应用未保存')
  await expect(page.locator('.draft-state')).toHaveCount(0)
})

test('a late saved draft keeps the page chosen after reload', async ({ page }) => {
  await createProject(page, '导航与延迟草稿')
  const workspace = await page.evaluate(() => sessionStorage.getItem('scmm-workspace')!)
  const project = await page.request.get('/api/v1/workspace', {
    headers: { 'X-SCMM-Workspace': workspace },
  })
  expect(project.ok()).toBeTruthy()
  const projectPath = (await project.json()).project.path
  let release!: () => void
  const delayed = new Promise<void>((resolve) => (release = resolve))
  await page.route('**/workspace/maintenance/draft', async (route) => {
    if (route.request().method() !== 'GET') return route.continue()
    await delayed
    await route.fulfill({ json: { project_path: projectPath, route: '/samples', forms: {} } })
  })
  const recovering = page.waitForRequest(
    (request) =>
      request.url().endsWith('/workspace/maintenance/draft') && request.method() === 'GET',
  )
  try {
    await page.reload()
    await recovering
    await navigate(page, '/raw')
    await expect(page.getByRole('heading', { name: '预览', exact: true })).toBeVisible()
    const checked = page.waitForResponse((response) =>
      response.url().endsWith('/maintenance/status'),
    )
    release()
    await checked
    await expect(page).toHaveURL(/\/raw$/)
  } finally {
    release()
  }
})

test('a save conflict can export this workspace and open the disk version', async ({ page }) => {
  await createProject(page, '保存冲突检查')
  const workspace = await page.evaluate(() => sessionStorage.getItem('scmm-workspace')!)
  const read = await page.request.get('/api/v1/workspace', {
    headers: { 'X-SCMM-Workspace': workspace },
  })
  const project = await read.json()
  const user = await (await page.request.get('/api/v1/auth/me')).json()
  const mutationHeaders = { 'X-SCMM-Client': 'web', 'X-SCMM-CSRF': user.csrf }
  const second = await page.request.post('/api/v1/workspaces', { headers: mutationHeaders })
  expect(second.ok()).toBeTruthy()
  const peer = await second.json()
  const headers = { ...mutationHeaders, 'X-SCMM-Workspace': peer.workspace_id }
  const opened = await page.request.post('/api/v1/workspace/project/open', {
    headers,
    data: { path: project.project.path, revision: peer.revision },
  })
  expect(opened.ok()).toBeTruthy()
  const disk = await opened.json()
  const saved = await page.request.post('/api/v1/workspace/project/save', {
    headers,
    data: { revision: disk.revision },
  })
  expect(saved.ok()).toBeTruthy()
  await page.getByRole('button', { name: '保存项目', exact: true }).click()
  await expect(page.getByText('磁盘上的项目已被其他会话保存。', { exact: false })).toBeVisible()
  const file = page.waitForEvent('download')
  await page.getByRole('button', { name: '导出当前工作区交换包', exact: true }).click()
  expect((await file).suggestedFilename()).toBe('current-workspace.scmm-exchange.zip')
  await page.getByRole('button', { name: '打开磁盘版本', exact: true }).click()
  await expect(page.getByRole('button', { name: '打开磁盘版本', exact: true })).toHaveCount(0)
  await expect(page.getByText('已打开磁盘上的项目版本。', { exact: true })).toBeVisible()
})
