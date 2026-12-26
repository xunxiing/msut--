import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'
import { useAuth } from '../stores/auth'

export function getAdminPath(): string {
  if (typeof window !== 'undefined') {
    const injected = (window as any).__MSUT_ADMIN_PATH__
    if (injected && typeof injected === 'string' && injected.startsWith('/')) {
      return injected.trim()
    }
  }
  return (import.meta.env.VITE_ADMIN_PATH || '/7f4c9a12').trim()
}

const adminPath = getAdminPath()

const routes: RouteRecordRaw[] = [
  { path: '/', name: 'home', meta: { title: '首页' }, component: () => import('../views/Home.vue') },
  { path: '/m', name: 'home-mobile', meta: { title: '首页' }, component: () => import('../views/HomeMobile.vue') },
  { path: '/about', name: 'about', meta: { title: '关于项目' }, component: () => import('../views/About.vue') },
  { path: '/dashboard', name: 'dashboard', meta: { title: '控制面板', requiresAuth: true }, component: () => import('../views/Dashboard.vue') },
  { path: '/my/resources', name: 'my-resources', meta: { title: '我的作品', requiresAuth: true }, component: () => import('../views/MyResources.vue') },
  { path: '/m/my/resources', name: 'my-resources-mobile', meta: { title: '我的作品', requiresAuth: true }, component: () => import('../views/MyResourcesMobile.vue') },
  { path: '/login', name: 'login', meta: { title: '登录' }, component: () => import('../views/Login.vue') },
  { path: '/register', name: 'register', meta: { title: '注册' }, component: () => import('../views/Register.vue') },
  { path: '/tutorials', name: 'tutorials', meta: { title: '教程问答' }, component: () => import('../views/TutorialRAG.vue') },
  { path: '/tutorials/library', name: 'tutorials-library', meta: { title: '教程知识库' }, component: () => import('../views/TutorialLibrary.vue') },
  { path: '/daily', name: 'daily-featured', meta: { title: '每日精选推荐' }, component: () => import('../views/DailyFeatured.vue') },
  // 动态读取 .env 中配置的专属隐蔽管理后台路径（优先读取后端运行时注入的 window.__MSUT_ADMIN_PATH__）
  { path: adminPath, name: 'admin-console', meta: { title: '管理控制中台' }, component: () => import('../views/AdminConsole.vue') },
  ...(adminPath !== '/7f4c9a12' ? [{ path: '/7f4c9a12', redirect: adminPath }] : []),
  ...(adminPath !== '/msut-manage-console' ? [{ path: '/msut-manage-console', redirect: adminPath }] : []),
  { path: '/daily/manage', redirect: '/' },

  { path: '/resources', name: 'resources', meta: { title: '免费模组库' }, component: () => import('../views/ResourceList.vue') },
  { path: '/m/resources', name: 'resources-mobile', meta: { title: '免费模组库' }, component: () => import('../views/ResourceListMobile.vue') },
  { path: '/external', name: 'external-resource', meta: { title: '站外资源' }, component: () => import('../views/ExternalResourceDetail.vue') },
  { path: '/upload', name: 'upload', meta: { title: '上传作品', requiresAuth: true }, component: () => import('../views/Upload.vue') },
  { path: '/dsl', name: 'dsl-tool', meta: { title: 'DSL 芯片代码生成器' }, component: () => import('../views/DSLTool.vue') },
  { path: '/skin', name: 'skin-generator', meta: { title: '甜瓜人皮肤生成器' }, component: () => import('../views/SkinGenerator.vue') },
  { path: '/watermark', name: 'watermark', meta: { title: '防盗水印检测' }, component: () => import('../views/Watermark.vue') },
  { path: '/share/:slug', name: 'resource-detail', meta: { title: '模组详情' }, component: () => import('../views/ResourceDetail.vue') },
  { path: '/creator/:username', name: 'creator-stats', meta: { title: '创作者主页' }, component: () => import('../views/CreatorStats.vue') },
  { path: '/tutorials/ai', name: 'tutorials-ai', meta: { title: 'AI 辅助创作' }, component: () => import('../views/TutorialAI.vue') },
]

const router = createRouter({
  history: createWebHistory(),
  routes,
})

router.beforeEach(async (to) => {
  const currentAdmin = getAdminPath()
  // 确保任意动态配置的 adminPath 都能精准匹配到 AdminConsole 组件
  if (to.path === currentAdmin && to.name !== 'admin-console') {
    if (!router.hasRoute('admin-console-runtime')) {
      router.addRoute({
        path: currentAdmin,
        name: 'admin-console-runtime',
        meta: { title: '管理控制中台' },
        component: () => import('../views/AdminConsole.vue'),
      })
    }
    return { path: to.fullPath, replace: true }
  }

  const auth = useAuth()
  if (auth.user === null) {
    // 首次进入或刷新后尝试同步会话
    await auth.fetchMe().catch(() => { })
  }
  if (to.meta.requiresAuth && !auth.user) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }
})

router.afterEach((to) => {
  if (to.meta && to.meta.title && to.name !== 'home' && to.name !== 'home-mobile') {
    document.title = `${to.meta.title} | MSUT 甜瓜联合科技`
  } else {
    document.title = 'MSUT 甜瓜联合科技 - 甜瓜游乐场模组下载_在线工具_存档创作社区'
  }
})

export default router
