<template>
  <div class="admin-console-page">
    <!-- 未登录锁定状态 -->
    <div v-if="!isLoggedIn" class="lock-wrapper">
      <div class="lock-card">
        <div class="lock-badge">
          <el-icon :size="32"><Lock /></el-icon>
        </div>
        <h2 class="lock-title">MSUT 控制台管理中台</h2>
        <p class="lock-desc">当前入口受专属管理员口令保护，请输入访问密钥</p>

        <el-form class="lock-form" @submit.prevent="handleLogin">
          <el-form-item>
            <el-input
              v-model="passwordInput"
              type="password"
              show-password
              size="large"
              placeholder="请输入 ADMIN_PASSWORD 管理口令..."
              :prefix-icon="Key"
              @keyup.enter="handleLogin"
            />
          </el-form-item>

          <el-button
            type="primary"
            size="large"
            class="submit-btn"
            :loading="loggingIn"
            @click="handleLogin"
          >
            解 锁 进 入
          </el-button>
        </el-form>

        <div class="lock-tips">
          <span>提示：后台隐蔽路径与管理密码可在根目录 <code>.env</code> 中随意定制</span>
        </div>
      </div>
    </div>

    <!-- 已登录控制台中台 -->
    <div v-else class="console-wrapper">
      <!-- 顶部控制栏 -->
      <header class="console-header">
        <div class="header-left">
          <div class="console-logo">
            <el-icon :size="24"><Monitor /></el-icon>
            <span class="logo-text">MSUT 管理控制中台</span>
          </div>
          <el-tag type="danger" effect="dark" size="small" class="admin-tag">超级管理鉴权通过</el-tag>
          <el-tag type="info" size="small" class="path-tag">
            当前安全路径: {{ currentAdminPath }}
          </el-tag>
        </div>

        <div class="header-right">
          <el-button size="small" @click="refreshAll" :loading="refreshing">
            <el-icon><Refresh /></el-icon>
            刷新数据
          </el-button>
          <el-button size="small" @click="goToFront">
            <el-icon><View /></el-icon>
            前往网站前台
          </el-button>
          <el-button size="small" type="danger" plain @click="handleLogout">
            <el-icon><SwitchButton /></el-icon>
            退出管理
          </el-button>
        </div>
      </header>

      <!-- 中间主工作区 -->
      <main class="console-main">
        <el-tabs v-model="activeTab" class="console-tabs" @tab-change="onTabChange">
          <!-- TAB 1: 运行大盘 (lazy 加载，提升切换流畅度) -->
          <el-tab-pane name="dashboard" lazy>
            <template #label>
              <span class="tab-label">
                <el-icon><Monitor /></el-icon> 运行大盘
              </span>
            </template>

            <div v-if="loadingStats" class="loading-box">
              <el-skeleton :rows="6" animated />
            </div>

            <div v-else-if="stats" class="dashboard-content">
              <!-- 四大核心指标卡片 -->
              <div class="metric-grid">
                <div class="metric-card card-users">
                  <div class="card-icon"><el-icon><User /></el-icon></div>
                  <div class="card-info">
                    <div class="label">注册用户总量</div>
                    <div class="value">{{ stats.metrics.usersCount.toLocaleString() }}</div>
                  </div>
                </div>

                <div class="metric-card card-mods">
                  <div class="card-icon"><el-icon><Box /></el-icon></div>
                  <div class="card-info">
                    <div class="label">模组作品总数</div>
                    <div class="value">{{ stats.metrics.resourcesCount.toLocaleString() }}</div>
                  </div>
                </div>

                <div class="metric-card card-files">
                  <div class="card-icon"><el-icon><Files /></el-icon></div>
                  <div class="card-info">
                    <div class="label">资源文件 / 体积</div>
                    <div class="value">
                      {{ stats.metrics.filesCount }} 份 / {{ formatBytes(stats.metrics.filesSizeBytes) }}
                    </div>
                  </div>
                </div>

                <div class="metric-card card-interactions">
                  <div class="card-icon"><el-icon><Star /></el-icon></div>
                  <div class="card-info">
                    <div class="label">全站获赞 / 评论</div>
                    <div class="value">
                      {{ stats.metrics.likesCount }} 赞 · {{ stats.metrics.commentsCount }} 评
                    </div>
                  </div>
                </div>

                <div class="metric-card card-today-dl clickable-card" @click="openAnalyticsTab">
                  <div class="card-icon"><el-icon><Download /></el-icon></div>
                  <div class="card-info">
                    <div class="label">今日下载人数 (独立 IP) / 次数</div>
                    <div class="value">
                      {{ (stats.metrics.todayDownloadUniqueIps ?? 0).toLocaleString() }} 人 · {{ (stats.metrics.todayDownloads ?? 0).toLocaleString() }} 次
                    </div>
                  </div>
                </div>

                <div class="metric-card card-today-ip clickable-card" @click="openAnalyticsTab">
                  <div class="card-icon"><el-icon><DataAnalysis /></el-icon></div>
                  <div class="card-info">
                    <div class="label">今日访问独立 IP (UV) / PV</div>
                    <div class="value">
                      {{ (stats.metrics.todayVisitUv ?? 0).toLocaleString() }} IP · {{ (stats.metrics.todayVisitPv ?? 0).toLocaleString() }} 次
                    </div>
                  </div>
                </div>
              </div>

              <!-- 系统环境状态检测面板 -->
              <el-card class="sys-health-card" shadow="never">
                <template #header>
                  <div class="card-header-flex">
                    <span class="title">⚡ 系统环境与核心服务监测</span>
                    <div class="header-actions-inline">
                      <el-button
                        size="small"
                        type="primary"
                        plain
                        :loading="pushingIndexNow"
                        @click="handlePushIndexNow"
                      >
                        🚀 一键推送全站到 Bing (IndexNow)
                      </el-button>
                      <el-tag size="small" type="success">服务运行正常</el-tag>
                    </div>
                  </div>
                </template>
                <div class="health-grid">
                  <div class="health-item">
                    <div class="item-title">Cloudflare R2 存储</div>
                    <div class="item-desc">
                      <el-tag v-if="stats.systemInfo.r2Configured" type="success" size="small">已就绪</el-tag>
                      <el-tag v-else type="warning" size="small">未配置</el-tag>
                      <span class="sub-text">Bucket: {{ stats.systemInfo.r2Bucket || '本地临时模拟' }}</span>
                    </div>
                  </div>

                  <div class="health-item">
                    <div class="item-title">AI / RAG 知识网关</div>
                    <div class="item-desc">
                      <el-tag v-if="stats.systemInfo.ragConfigured" type="success" size="small">已连接</el-tag>
                      <el-tag v-else type="info" size="small">未开启</el-tag>
                      <span class="sub-text">Model: {{ stats.systemInfo.ragModel || '未设定' }}</span>
                    </div>
                  </div>

                  <div class="health-item">
                    <div class="item-title">SQLite 数据库体积</div>
                    <div class="item-desc">
                      <el-tag type="primary" size="small">WAL 模式</el-tag>
                      <span class="sub-text">{{ formatBytes(stats.systemInfo.dbSizeBytes) }}</span>
                    </div>
                  </div>

                  <div class="health-item">
                    <div class="item-title">HTTPS / 安全通道</div>
                    <div class="item-desc">
                      <el-tag :type="stats.systemInfo.httpsEnabled ? 'success' : 'info'" size="small">
                        {{ stats.systemInfo.httpsEnabled ? 'HTTPS 启用' : 'HTTP 模式' }}
                      </el-tag>
                    </div>
                  </div>
                </div>
              </el-card>

              <!-- 最新动态双栏 -->
              <div class="activity-row">
                <!-- 最新注册用户 -->
                <el-card class="activity-card" shadow="never">
                  <template #header>
                    <div class="card-header-flex">
                      <span class="title">👥 最新注册成员</span>
                      <el-button text size="small" @click="activeTab = 'users'">查看全部</el-button>
                    </div>
                  </template>
                  <div class="feed-list">
                    <div v-for="u in stats.recentUsers" :key="u.id" class="feed-item">
                      <el-avatar :size="36" :src="u.avatarUrl || undefined">
                        {{ (u.username || 'U').slice(0, 1).toUpperCase() }}
                      </el-avatar>
                      <div class="feed-info">
                        <div class="feed-name">{{ u.username }}</div>
                        <div class="feed-sub">注册时间: {{ formatTime(u.createdAt) }} · 发布作品: {{ u.resourceCount }} 个</div>
                      </div>
                    </div>
                  </div>
                </el-card>

                <!-- 最新发布作品 -->
                <el-card class="activity-card" shadow="never">
                  <template #header>
                    <div class="card-header-flex">
                      <span class="title">📦 最新上传模组</span>
                      <el-button text size="small" @click="activeTab = 'resources'">查看全部</el-button>
                    </div>
                  </template>
                  <div class="feed-list">
                    <div v-for="r in stats.recentResources" :key="r.id" class="feed-item">
                      <img
                        :src="r.coverUrl || '/placeholder.png'"
                        class="mod-thumb"
                        loading="lazy"
                        @error="handleImgError"
                      />
                      <div class="feed-info">
                        <div class="feed-name-row">
                          <span class="feed-name">{{ r.title }}</span>
                          <span class="feed-author">作者: {{ r.authorName }}</span>
                        </div>
                        <div class="feed-sub">
                          {{ formatTime(r.createdAt) }} · {{ r.likes }} 获赞 · {{ r.downloadCount }} 下载
                        </div>
                      </div>
                      <el-button text size="small" @click="openExternal(r.shareUrl)">查看</el-button>
                    </div>
                  </div>
                </el-card>
              </div>
            </div>
          </el-tab-pane>

          <!-- TAB 2: 流量与下载分析 (lazy 加载) -->
          <el-tab-pane name="analytics" lazy>
            <template #label>
              <span class="tab-label">
                <el-icon><DataAnalysis /></el-icon> 流量与下载分析
              </span>
            </template>

            <div class="analytics-panel">
              <!-- 工具栏 -->
              <div class="daily-toolbar">
                <div class="toolbar-left">
                  <span class="label">分析日期 (北京时间):</span>
                  <el-date-picker
                    v-model="analyticsDate"
                    type="date"
                    value-format="YYYY-MM-DD"
                    placeholder="选择日期"
                    :clearable="false"
                    @change="loadAnalytics"
                  />
                  <el-radio-group v-model="analyticsDays" size="small" @change="loadAnalytics">
                    <el-radio-button :value="7">近 7 天</el-radio-button>
                    <el-radio-button :value="14">近 14 天</el-radio-button>
                    <el-radio-button :value="30">近 30 天</el-radio-button>
                  </el-radio-group>
                </div>
                <div class="toolbar-right">
                  <el-button size="small" type="primary" :loading="loadingAnalytics" @click="loadAnalytics">
                    <el-icon><Refresh /></el-icon>
                    刷新统计
                  </el-button>
                </div>
              </div>

              <div v-if="loadingAnalytics && !analytics" class="loading-box">
                <el-skeleton :rows="8" animated />
              </div>

              <div v-else-if="analytics" class="analytics-content">
                <!-- 6 大核心实时指标 -->
                <div class="analytics-kpi-grid">
                  <div class="kpi-card kpi-cyan">
                    <div class="kpi-label">当日下载人数 (独立 IP)</div>
                    <div class="kpi-val">{{ analytics.summary.todayDownloadUniqueIps.toLocaleString() }}</div>
                    <div class="kpi-sub">总下载 {{ analytics.summary.todayDownloads }} 次 · 登录用户 {{ analytics.summary.todayDownloadUniqueUsers }} 人</div>
                  </div>

                  <div class="kpi-card kpi-emerald">
                    <div class="kpi-label">当日独立访问 IP (UV)</div>
                    <div class="kpi-val">{{ analytics.summary.todayVisitUv.toLocaleString() }}</div>
                    <div class="kpi-sub">当日接口/页面访问 {{ analytics.summary.todayVisitPv }} 次 (PV)</div>
                  </div>

                  <div class="kpi-card kpi-violet">
                    <div class="kpi-label">当日皮肤生成器调用</div>
                    <div class="kpi-val">{{ analytics.summary.todaySkinConverts.toLocaleString() }}</div>
                    <div class="kpi-sub">包含转换预览与 .melmod 导出</div>
                  </div>

                  <div class="kpi-card kpi-amber">
                    <div class="kpi-label">当日新增用户 / 作品</div>
                    <div class="kpi-val">+{{ analytics.summary.todayNewUsers }} / +{{ analytics.summary.todayNewResources }}</div>
                    <div class="kpi-sub">统计日期: {{ analytics.summary.date }}</div>
                  </div>

                  <div class="kpi-card kpi-blue">
                    <div class="kpi-label">全站累计总下载量</div>
                    <div class="kpi-val">{{ analytics.summary.totalDownloadsAllTime.toLocaleString() }}</div>
                    <div class="kpi-sub">所有模组历史下载总和</div>
                  </div>

                  <div class="kpi-card kpi-slate">
                    <div class="kpi-label">累计记录独立 IP 数</div>
                    <div class="kpi-val">{{ analytics.summary.totalUniqueIpsAllTime.toLocaleString() }}</div>
                    <div class="kpi-sub">全站访问与下载去重 IP</div>
                  </div>
                </div>

                <!-- 24 小时分时段柱状图 -->
                <el-card class="analytics-card" shadow="never">
                  <template #header>
                    <div class="card-header-flex">
                      <span class="title">⏱️ {{ analytics.summary.date }} 分时段 (00:00 - 23:00) 数据分布</span>
                      <el-radio-group v-model="hourlyChartMode" size="small">
                        <el-radio-button value="downloads">下载次数 & 下载人数</el-radio-button>
                        <el-radio-button value="visits">独立 IP (UV) & 访问量 (PV)</el-radio-button>
                      </el-radio-group>
                    </div>
                  </template>

                  <div class="chart-legend">
                    <template v-if="hourlyChartMode === 'downloads'">
                      <span class="legend-item"><i class="dot dot-cyan"></i>下载次数</span>
                      <span class="legend-item"><i class="dot dot-emerald"></i>独立下载人数 (IP)</span>
                    </template>
                    <template v-else>
                      <span class="legend-item"><i class="dot dot-blue"></i>访问量 (PV)</span>
                      <span class="legend-item"><i class="dot dot-amber"></i>独立访问 IP (UV)</span>
                    </template>
                  </div>

                  <div class="hourly-chart">
                    <div
                      v-for="item in analytics.hourly"
                      :key="item.hour"
                      class="hour-col"
                      :title="`${item.label} | 下载: ${item.downloads}次 (${item.downloadIps}人) | 访问: ${item.visits} PV (${item.uniqueIps} IP)`"
                    >
                      <div class="bar-val-top">
                        {{ hourlyChartMode === 'downloads' ? (item.downloads || '') : (item.uniqueIps || '') }}
                      </div>
                      <div class="bar-pair">
                        <template v-if="hourlyChartMode === 'downloads'">
                          <div
                            class="bar bar-cyan"
                            :style="{ height: calcBarPct(item.downloads, maxHourlyPrimary) + '%' }"
                          ></div>
                          <div
                            class="bar bar-emerald"
                            :style="{ height: calcBarPct(item.downloadIps, maxHourlyPrimary) + '%' }"
                          ></div>
                        </template>
                        <template v-else>
                          <div
                            class="bar bar-blue"
                            :style="{ height: calcBarPct(item.visits, maxHourlyPrimary) + '%' }"
                          ></div>
                          <div
                            class="bar bar-amber"
                            :style="{ height: calcBarPct(item.uniqueIps, maxHourlyPrimary) + '%' }"
                          ></div>
                        </template>
                      </div>
                      <div class="bar-label">{{ String(item.hour).padStart(2, '0') }}</div>
                    </div>
                  </div>
                </el-card>

                <!-- 近 N 天趋势图 -->
                <el-card class="analytics-card" shadow="never">
                  <template #header>
                    <div class="card-header-flex">
                      <span class="title">📈 近 {{ analyticsDays }} 天每日下载与独立访客趋势</span>
                      <div class="chart-legend inline-legend">
                        <span class="legend-item"><i class="dot dot-cyan"></i>每日下载次数</span>
                        <span class="legend-item"><i class="dot dot-amber"></i>每日独立 IP (UV)</span>
                      </div>
                    </div>
                  </template>
                  <div class="trend-chart">
                    <div
                      v-for="d in analytics.dailyTrend"
                      :key="d.date"
                      class="trend-col"
                      :class="{ 'is-selected': d.date === analytics.summary.date }"
                      :title="`${d.date} | 下载: ${d.downloads}次 (${d.downloadIps}人) | 访客: ${d.uniqueIps} IP (${d.visits} PV) | 新增用户: ${d.newUsers} | 新增作品: ${d.newResources}`"
                      @click="selectTrendDate(d.date)"
                    >
                      <div class="bar-val-top">{{ d.downloads || d.uniqueIps ? `${d.downloads}/${d.uniqueIps}` : '' }}</div>
                      <div class="bar-pair trend-pair">
                        <div class="bar bar-cyan" :style="{ height: calcBarPct(d.downloads, maxTrendVal) + '%' }"></div>
                        <div class="bar bar-amber" :style="{ height: calcBarPct(d.uniqueIps, maxTrendVal) + '%' }"></div>
                      </div>
                      <div class="bar-label">{{ d.shortDate }}</div>
                    </div>
                  </div>
                </el-card>

                <!-- 热门下载 + 功能模块分布 -->
                <div class="activity-row">
                  <el-card class="activity-card" shadow="never">
                    <template #header>
                      <div class="card-header-flex">
                        <span class="title">🔥 当日热门下载作品 Top 10</span>
                        <el-tag size="small" type="info">{{ analytics.topDownloadedToday.length }} 项</el-tag>
                      </div>
                    </template>
                    <div v-if="analytics.topDownloadedToday.length === 0" class="empty-hint">
                      当日暂无作品下载记录
                    </div>
                    <div v-else class="feed-list">
                      <div v-for="(r, idx) in analytics.topDownloadedToday" :key="r.resourceId" class="feed-item">
                        <span class="rank-badge" :class="'rank-' + (idx + 1)">{{ idx + 1 }}</span>
                        <img
                          :src="r.coverUrl || '/placeholder.png'"
                          class="mod-thumb"
                          loading="lazy"
                          @error="handleImgError"
                        />
                        <div class="feed-info">
                          <div class="feed-name-row">
                            <span class="feed-name">{{ r.title }}</span>
                            <span class="feed-author">{{ r.authorName }}</span>
                          </div>
                          <div class="feed-sub">
                            下载 <strong>{{ r.downloads }}</strong> 次 · 独立 IP <strong>{{ r.uniqueIps }}</strong> 人
                          </div>
                        </div>
                        <el-button v-if="r.shareUrl" text size="small" @click="openExternal(r.shareUrl)">查看</el-button>
                      </div>
                    </div>
                  </el-card>

                  <el-card class="activity-card" shadow="never">
                    <template #header>
                      <div class="card-header-flex">
                        <span class="title">🧩 当日各功能模块访问热度</span>
                        <el-tag size="small" type="info">按请求统计</el-tag>
                      </div>
                    </template>
                    <div v-if="analytics.featureBreakdownToday.length === 0" class="empty-hint">
                      当日暂无模块访问数据
                    </div>
                    <div v-else class="feature-list">
                      <div v-for="f in analytics.featureBreakdownToday" :key="f.module" class="feature-row">
                        <div class="feature-head">
                          <span class="feature-name">{{ f.module }}</span>
                          <span class="feature-meta">{{ f.count }} 次 · {{ f.uniqueIps }} 独立 IP</span>
                        </div>
                        <div class="feature-bar-bg">
                          <div
                            class="feature-bar-fill"
                            :style="{ width: calcBarPct(f.count, maxFeatureCount) + '%' }"
                          ></div>
                        </div>
                      </div>
                    </div>
                  </el-card>
                </div>

                <!-- 活跃 IP + 最近下载流水 -->
                <div class="activity-row">
                  <el-card class="activity-card" shadow="never">
                    <template #header>
                      <div class="card-header-flex">
                        <span class="title">🌐 当日活跃 IP 排行 Top 10</span>
                        <el-tag size="small" type="warning">可用于排查爬虫/异常流量</el-tag>
                      </div>
                    </template>
                    <el-table :data="analytics.topIpsToday" size="small" class="mini-dark-table" empty-text="当日暂无 IP 访问记录">
                      <el-table-column prop="ip" label="客户端 IP" min-width="135" />
                      <el-table-column prop="visits" label="访问 PV" width="82" align="center" />
                      <el-table-column prop="downloads" label="下载次" width="76" align="center" />
                      <el-table-column label="最近活跃" width="90" align="right">
                        <template #default="{ row }">{{ (row.lastSeen || '').slice(11, 19) }}</template>
                      </el-table-column>
                    </el-table>
                  </el-card>

                  <el-card class="activity-card" shadow="never">
                    <template #header>
                      <div class="card-header-flex">
                        <span class="title">⚡ 最近实时下载流水</span>
                        <el-tag size="small" type="success">最新 15 条</el-tag>
                      </div>
                    </template>
                    <el-table :data="analytics.recentDownloads" size="small" class="mini-dark-table" empty-text="暂无下载记录">
                      <el-table-column prop="resourceTitle" label="作品" min-width="120" show-overflow-tooltip />
                      <el-table-column prop="username" label="用户" width="84" show-overflow-tooltip />
                      <el-table-column prop="ip" label="IP" width="120" show-overflow-tooltip />
                      <el-table-column label="时间" width="106" align="right">
                        <template #default="{ row }">{{ (row.createdAt || '').slice(5, 16) }}</template>
                      </el-table-column>
                    </el-table>
                  </el-card>
                </div>
              </div>
            </div>
          </el-tab-pane>

          <!-- TAB 3: 每日推荐调度 (lazy 加载) -->
          <el-tab-pane name="daily" lazy>
            <template #label>
              <span class="tab-label">
                <el-icon><Star /></el-icon> 每日推荐调度
              </span>
            </template>

            <div class="daily-panel">
              <!-- 工具栏 -->
              <div class="daily-toolbar">
                <div class="toolbar-left">
                  <span class="label">调度目标日期:</span>
                  <el-date-picker
                    v-model="targetDate"
                    type="date"
                    value-format="YYYY-MM-DD"
                    placeholder="选择日期"
                    :clearable="false"
                    @change="loadDailyData"
                  />
                  <el-tag v-if="dailyData?.isManual" type="warning" effect="dark">
                    ⚠️ 当前日期已启用人工定制调度
                  </el-tag>
                  <el-tag v-else type="success" effect="plain">
                    ✨ 当前生效算法伪随机自然轮播
                  </el-tag>
                </div>

                <div class="toolbar-right">
                  <el-button
                    v-if="dailyData?.isManual"
                    type="danger"
                    plain
                    :loading="savingDaily"
                    @click="handleResetDaily"
                  >
                    恢复算法自然轮播
                  </el-button>
                  <el-button
                    type="primary"
                    :loading="savingDaily"
                    @click="handleSaveDaily"
                  >
                    保存今日调度配置
                  </el-button>
                </div>
              </div>

              <div v-if="loadingDaily" class="loading-box">
                <el-skeleton :rows="8" animated />
              </div>

              <div v-else-if="dailyData" class="daily-layout">
                <!-- 左侧：今日设定区域 (Hero + 精选) -->
                <div class="daily-left">
                  <!-- 镇站之宝区 -->
                  <div class="section-box">
                    <div class="section-header">
                      <span class="sec-title">👑 今日镇站之宝 (Hero Mod)</span>
                      <span class="sec-hint">居中大卡片推荐，全天唯一重点展示</span>
                    </div>

                    <div v-if="selectedHero" class="hero-selected-card">
                      <img
                        :src="selectedHero.coverUrl || '/placeholder.png'"
                        class="hero-img"
                        @error="handleImgError"
                      />
                      <div class="hero-body">
                        <div class="hero-title">{{ selectedHero.title }}</div>
                        <div class="hero-meta">
                          作者: {{ selectedHero.author }} · 今日算法评分: {{ selectedHero.dailyScore }}
                        </div>
                        <div class="hero-actions">
                          <el-button size="small" type="danger" text @click="clearHero">移除镇站</el-button>
                        </div>
                      </div>
                    </div>
                    <div v-else class="hero-empty-box">
                      <span>尚未手动指定镇站之宝，系统将自动按最高算力排序选取第一名</span>
                    </div>
                  </div>

                  <!-- 12 精选列表区 -->
                  <div class="section-box">
                    <div class="section-header">
                      <div class="sec-title-row">
                        <span class="sec-title">🎯 今日 12 精选列表</span>
                        <el-tag size="small" type="info">{{ selectedPicks.length }} / 12</el-tag>
                      </div>
                      <span class="sec-hint">若未选满 12 个，系统将按每日种子算法自动补足</span>
                    </div>

                    <div v-if="selectedPicks.length === 0" class="picks-empty">
                      暂未手动指定精选，目前完全由算法轮播生成
                    </div>
                    <div v-else class="picks-grid">
                      <div
                        v-for="item in selectedPicks"
                        :key="item.id"
                        class="pick-item-card"
                      >
                        <img
                          :src="item.coverUrl || '/placeholder.png'"
                          class="pick-img"
                          @error="handleImgError"
                        />
                        <div class="pick-info">
                          <div class="pick-title" :title="item.title">{{ item.title }}</div>
                          <div class="pick-sub">评分: {{ item.dailyScore }}</div>
                        </div>
                        <el-button
                          type="danger"
                          text
                          circle
                          size="small"
                          @click="removePick(item.id)"
                        >
                          ✕
                        </el-button>
                      </div>
                    </div>
                  </div>
                </div>

                <!-- 右侧：候选作品池 (分页展示，避免 150+ 个 DOM 同时渲染导致掉帧) -->
                <div class="daily-right">
                  <div class="section-box full-height">
                    <div class="section-header">
                      <span class="sec-title">📚 候选作品池 (共 {{ filteredCandidates.length }} 款)</span>
                      <el-input
                        v-model="candidateSearch"
                        size="small"
                        placeholder="搜索标题或作者..."
                        clearable
                        style="width: 180px;"
                        @input="candPage = 1"
                      />
                    </div>

                    <div class="candidate-scroll-list">
                      <div
                        v-for="item in pagedCandidates"
                        :key="item.id"
                        class="candidate-row"
                      >
                        <img
                          :src="item.coverUrl || '/placeholder.png'"
                          class="cand-thumb"
                          loading="lazy"
                          @error="handleImgError"
                        />
                        <div class="cand-details">
                          <div class="cand-name" :title="item.title">{{ item.title }}</div>
                          <div class="cand-sub">
                            {{ item.author }} · 获赞: {{ item.likes }} · 评分: {{ item.dailyScore }}
                          </div>
                        </div>
                        <div class="cand-btns">
                          <el-button
                            size="small"
                            type="primary"
                            plain
                            @click="setAsHero(item)"
                          >
                            设为镇站
                          </el-button>
                          <el-button
                            size="small"
                            :disabled="isPickSelected(item.id)"
                            @click="addToPicks(item)"
                          >
                            {{ isPickSelected(item.id) ? '已在精选' : '+ 加入精选' }}
                          </el-button>
                        </div>
                      </div>
                    </div>

                    <!-- 候选池分页 -->
                    <div v-if="filteredCandidates.length > candPageSize" class="cand-pagination">
                      <el-pagination
                        v-model:current-page="candPage"
                        :page-size="candPageSize"
                        :total="filteredCandidates.length"
                        layout="prev, pager, next"
                        small
                      />
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </el-tab-pane>

          <!-- TAB 3: 全站模组管理 (lazy 加载) -->
          <el-tab-pane name="resources" lazy>
            <template #label>
              <span class="tab-label">
                <el-icon><Box /></el-icon> 模组资源管理
              </span>
            </template>

            <div class="res-manage-panel">
              <!-- 筛选工具栏 -->
              <div class="table-toolbar">
                <div class="filter-left">
                  <el-input
                    v-model="resSearch"
                    placeholder="输入模组标题、作者或描述搜索..."
                    clearable
                    style="width: 260px;"
                    @keyup.enter="loadResources(1)"
                    @clear="loadResources(1)"
                  />
                  <el-select v-model="resSort" style="width: 140px;" @change="loadResources(1)">
                    <el-option label="最新发布" value="latest" />
                    <el-option label="最多点赞" value="likes" />
                    <el-option label="最多下载" value="downloads" />
                    <el-option label="最多文件" value="files" />
                  </el-select>
                  <el-button type="primary" @click="loadResources(1)">
                    搜索
                  </el-button>
                </div>
                <div class="filter-right">
                  <span class="total-text">共 {{ resTotal }} 项作品</span>
                </div>
              </div>

              <!-- 表格 -->
              <el-table
                v-loading="loadingRes"
                :data="resItems"
                stripe
                style="width: 100%"
                class="mod-table"
              >
                <el-table-column prop="id" label="ID" width="70" />
                <el-table-column label="封面" width="90">
                  <template #default="{ row }">
                    <img
                      :src="row.coverUrl || '/placeholder.png'"
                      class="table-cover"
                      loading="lazy"
                      @error="handleImgError"
                    />
                  </template>
                </el-table-column>
                <el-table-column prop="title" label="模组标题" min-width="160">
                  <template #default="{ row }">
                    <div class="table-title">{{ row.title }}</div>
                    <div class="table-slug">/share/{{ row.slug }}</div>
                  </template>
                </el-table-column>
                <el-table-column prop="authorName" label="创作者" width="120" />
                <el-table-column label="数据" width="130">
                  <template #default="{ row }">
                    <div class="data-tag">❤️ {{ row.likesCount }} 赞</div>
                    <div class="data-tag">⬇️ {{ row.downloadCount }} 次下载</div>
                  </template>
                </el-table-column>
                <el-table-column label="文件/体积" width="130">
                  <template #default="{ row }">
                    <div>{{ row.filesCount }} 个文件</div>
                    <div class="sub-text">{{ formatBytes(row.totalSizeBytes) }}</div>
                  </template>
                </el-table-column>
                <el-table-column label="发布时间" width="160">
                  <template #default="{ row }">
                    {{ formatTime(row.createdAt) }}
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="160" fixed="right">
                  <template #default="{ row }">
                    <el-button text size="small" type="primary" @click="openExternal(row.shareUrl)">
                      查看
                    </el-button>
                    <el-button text size="small" type="danger" @click="confirmDeleteResource(row)">
                      下架删除
                    </el-button>
                  </template>
                </el-table-column>
              </el-table>

              <!-- 分页 -->
              <div class="pagination-bar">
                <el-pagination
                  v-model:current-page="resPage"
                  v-model:page-size="resPageSize"
                  :total="resTotal"
                  layout="prev, pager, next, sizes"
                  :page-sizes="[15, 30, 50]"
                  @current-change="loadResources"
                  @size-change="loadResources(1)"
                />
              </div>
            </div>
          </el-tab-pane>

          <!-- TAB 4: 注册用户管理 (lazy 加载) -->
          <el-tab-pane name="users" lazy>
            <template #label>
              <span class="tab-label">
                <el-icon><User /></el-icon> 注册用户管理
              </span>
            </template>

            <div class="users-panel">
              <div class="table-toolbar">
                <div class="filter-left">
                  <el-input
                    v-model="userSearch"
                    placeholder="搜索用户名或个性签名..."
                    clearable
                    style="width: 260px;"
                    @keyup.enter="loadUsers(1)"
                    @clear="loadUsers(1)"
                  />
                  <el-button type="primary" @click="loadUsers(1)">搜索</el-button>
                </div>
                <div class="filter-right">
                  <span class="total-text">共 {{ userTotal }} 位用户</span>
                </div>
              </div>

              <el-table
                v-loading="loadingUsers"
                :data="userItems"
                stripe
                style="width: 100%"
              >
                <el-table-column prop="id" label="UID" width="80" />
                <el-table-column label="头像" width="70">
                  <template #default="{ row }">
                    <el-avatar :size="32" :src="row.avatarUrl || undefined">
                      {{ (row.username || 'U').slice(0, 1).toUpperCase() }}
                    </el-avatar>
                  </template>
                </el-table-column>
                <el-table-column prop="username" label="用户名" min-width="140" />
                <el-table-column prop="signature" label="个性签名" min-width="200">
                  <template #default="{ row }">
                    <span v-if="row.signature">{{ row.signature }}</span>
                    <span v-else class="sub-text">(未填写)</span>
                  </template>
                </el-table-column>
                <el-table-column prop="resourceCount" label="已发布作品" width="110" />
                <el-table-column label="注册时间" width="160">
                  <template #default="{ row }">
                    {{ formatTime(row.createdAt) }}
                  </template>
                </el-table-column>
                <el-table-column label="操作" width="120" fixed="right">
                  <template #default="{ row }">
                    <el-button text size="small" type="danger" @click="confirmDeleteUser(row)">
                      注销用户
                    </el-button>
                  </template>
                </el-table-column>
              </el-table>

              <div class="pagination-bar">
                <el-pagination
                  v-model:current-page="userPage"
                  v-model:page-size="userPageSize"
                  :total="userTotal"
                  layout="prev, pager, next, sizes"
                  :page-sizes="[20, 50, 100]"
                  @current-change="loadUsers"
                  @size-change="loadUsers(1)"
                />
              </div>
            </div>
          </el-tab-pane>

          <!-- TAB 5: 安全与配置说明 (lazy 加载) -->
          <el-tab-pane name="config" lazy>
            <template #label>
              <span class="tab-label">
                <el-icon><Setting /></el-icon> 安全与配置指南
              </span>
            </template>

            <div class="config-guide">
              <el-card class="guide-card" shadow="never">
                <template #header>
                  <span class="title">🔐 隐蔽管理路径与密钥配置方法</span>
                </template>
                <div class="guide-body">
                  <p>本管理后台具备极高隐蔽性，全站前台任何链接均不包含此路径，且支持随时在服务端配置文件中自定义：</p>
                  
                  <div class="code-block">
                    <div class="block-label">服务端根目录 .env 文件示例</div>
                    <pre><code># 设定您的专属隐蔽后台路径（支持自由命名）
ADMIN_PATH=/my-secret-console-99
VITE_ADMIN_PATH=/my-secret-console-99

# 设定超级管理员访问口令
ADMIN_PASSWORD=your-super-strong-password-here</code></pre>
                  </div>

                  <h4>安全最佳实践：</h4>
                  <ul>
                    <li><strong>不要向外界公开或分享此路径</strong>：该路径是防恶意扫描的第一道防线。</li>
                    <li><strong>修改口令立即生效</strong>：修改 <code>ADMIN_PASSWORD</code> 后，旧的管理员会话将在下次校验时自动失效。</li>
                    <li><strong>退出登录自动销毁 Session</strong>：点击右上角“退出管理”可立即抹除本地所有管理员 Token。</li>
                  </ul>
                </div>
              </el-card>
            </div>
          </el-tab-pane>
        </el-tabs>
      </main>
    </div>
  </div>
</template>

<script setup lang="ts">
import { ref, computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  Lock,
  Key,
  Monitor,
  User,
  Files,
  Star,
  Refresh,
  View,
  SwitchButton,
  Box,
  Setting,
  Download,
  DataAnalysis,
} from '@element-plus/icons-vue'
import {
  getAdminToken,
  clearAdminToken,
  adminLogin,
  adminCheck,
  fetchAdminStats,
  fetchAdminAnalytics,
  pushAdminIndexNow,
  fetchAdminResources,
  deleteAdminResource,
  fetchAdminUsers,
  deleteAdminUser,
  fetchAdminDaily,
  overrideAdminDaily,
  resetAdminDaily,
  type AdminStatsResponse,
  type AdminAnalyticsResponse,
  type AdminResourceItem,
  type AdminUserItem,
  type AdminDailyStatus,
  type AdminDailyCandidate,
} from '../api/admin'

const router = useRouter()

// 状态
const isLoggedIn = ref(false)
const passwordInput = ref('')
const loggingIn = ref(false)
const currentAdminPath = ref((window as any).__MSUT_ADMIN_PATH__ || import.meta.env.VITE_ADMIN_PATH || '/7f4c9a12')

const activeTab = ref('dashboard')
const refreshing = ref(false)

// Dashboard Stats
const loadingStats = ref(false)
const stats = ref<AdminStatsResponse | null>(null)
const pushingIndexNow = ref(false)

async function handlePushIndexNow() {
  pushingIndexNow.value = true
  try {
    const res = await pushAdminIndexNow()
    ElMessage.success(res.message || `已向 Bing / IndexNow 推送 ${res.submittedCount} 条 URL！`)
  } catch (err: any) {
    ElMessage.error(err.response?.data?.error || 'IndexNow 推送失败，请确认线上已部署最新代码')
  } finally {
    pushingIndexNow.value = false
  }
}

// Analytics
function getBeijingToday(): string {
  const now = new Date(Date.now() + 8 * 3600 * 1000)
  return now.toISOString().slice(0, 10)
}
const analyticsDate = ref(getBeijingToday())
const analyticsDays = ref(7)
const loadingAnalytics = ref(false)
const analytics = ref<AdminAnalyticsResponse | null>(null)
const hourlyChartMode = ref<'downloads' | 'visits'>('downloads')

// Daily Recommendations
const targetDate = ref(getBeijingToday())
const loadingDaily = ref(false)
const savingDaily = ref(false)
const dailyData = ref<AdminDailyStatus | null>(null)
const selectedHeroId = ref<number | null>(null)
const selectedPickedIds = ref<number[]>([])
const candidateSearch = ref('')
const candPage = ref(1)
const candPageSize = ref(20)

// Resources
const loadingRes = ref(false)
const resItems = ref<AdminResourceItem[]>([])
const resTotal = ref(0)
const resPage = ref(1)
const resPageSize = ref(15)
const resSearch = ref('')
const resSort = ref('latest')

// Users
const loadingUsers = ref(false)
const userItems = ref<AdminUserItem[]>([])
const userTotal = ref(0)
const userPage = ref(1)
const userPageSize = ref(20)
const userSearch = ref('')

// 安全的图片防崩兜底函数（防止 404 死循环造成浏览器卡死）
const FALLBACK_IMG = '/placeholder.png'
function handleImgError(e: Event) {
  const target = e.target as HTMLImageElement
  if (target) {
    target.onerror = null // 关键：彻底解除监听，避免触发死循环
    if (target.src !== window.location.origin + FALLBACK_IMG) {
      target.src = FALLBACK_IMG
    }
  }
}

// 初始化验证
onMounted(async () => {
  const token = getAdminToken()
  if (token) {
    try {
      const res = await adminCheck()
      if (res.ok) {
        isLoggedIn.value = true
        currentAdminPath.value = res.adminPath || currentAdminPath.value
        loadStats()
      }
    } catch {
      clearAdminToken()
      isLoggedIn.value = false
    }
  }
})

// 登录
async function handleLogin() {
  if (!passwordInput.value.trim()) {
    ElMessage.warning('请输入管理口令')
    return
  }
  loggingIn.value = true
  try {
    const res = await adminLogin(passwordInput.value.trim())
    if (res.ok) {
      ElMessage.success('管理员认证成功！')
      isLoggedIn.value = true
      currentAdminPath.value = res.adminPath || currentAdminPath.value
      passwordInput.value = ''
      loadStats()
    }
  } catch (err: any) {
    ElMessage.error(err.response?.data?.error || '管理口令验证失败')
  } finally {
    loggingIn.value = false
  }
}

// 退出
function handleLogout() {
  clearAdminToken()
  isLoggedIn.value = false
  ElMessage.info('已退出管理后台')
}

function goToFront() {
  router.push('/')
}

async function refreshAll() {
  refreshing.value = true
  try {
    if (activeTab.value === 'dashboard') await loadStats()
    else if (activeTab.value === 'analytics') await loadAnalytics()
    else if (activeTab.value === 'daily') await loadDailyData()
    else if (activeTab.value === 'resources') await loadResources()
    else if (activeTab.value === 'users') await loadUsers()
    ElMessage.success('数据已更新')
  } finally {
    refreshing.value = false
  }
}

function openAnalyticsTab() {
  activeTab.value = 'analytics'
  if (!analytics.value) loadAnalytics()
}

function onTabChange(tab: any) {
  if (tab === 'dashboard' && !stats.value) loadStats()
  else if (tab === 'analytics' && !analytics.value) loadAnalytics()
  else if (tab === 'daily' && !dailyData.value) loadDailyData()
  else if (tab === 'resources' && resItems.value.length === 0) loadResources(1)
  else if (tab === 'users' && userItems.value.length === 0) loadUsers(1)
}

// Analytics loader & chart helpers
async function loadAnalytics() {
  loadingAnalytics.value = true
  try {
    analytics.value = await fetchAdminAnalytics({
      date: analyticsDate.value,
      days: analyticsDays.value,
    })
  } catch (err: any) {
    ElMessage.error(err.response?.data?.error || '加载流量与下载分析失败')
  } finally {
    loadingAnalytics.value = false
  }
}

function selectTrendDate(dateStr: string) {
  analyticsDate.value = dateStr
  loadAnalytics()
}

const maxHourlyPrimary = computed(() => {
  if (!analytics.value) return 1
  if (hourlyChartMode.value === 'downloads') {
    return Math.max(1, ...analytics.value.hourly.map(h => Math.max(h.downloads, h.downloadIps)))
  }
  return Math.max(1, ...analytics.value.hourly.map(h => Math.max(h.visits, h.uniqueIps)))
})

const maxTrendVal = computed(() => {
  if (!analytics.value) return 1
  return Math.max(1, ...analytics.value.dailyTrend.map(d => Math.max(d.downloads, d.uniqueIps)))
})

const maxFeatureCount = computed(() => {
  if (!analytics.value || analytics.value.featureBreakdownToday.length === 0) return 1
  return Math.max(1, ...analytics.value.featureBreakdownToday.map(f => f.count))
})

function calcBarPct(val: number, maxVal: number): number {
  if (!val || maxVal <= 0) return 0
  return Math.max(4, Math.round((val / maxVal) * 100))
}

// 1. 加载 Dashboard Stats
async function loadStats() {
  loadingStats.value = true
  try {
    const res = await fetchAdminStats()
    stats.value = res
  } catch (err: any) {
    ElMessage.error(err.response?.data?.error || '加载统计数据失败')
  } finally {
    loadingStats.value = false
  }
}

// 2. 加载 Daily Data
async function loadDailyData() {
  loadingDaily.value = true
  try {
    const res = await fetchAdminDaily(targetDate.value)
    dailyData.value = res
    selectedHeroId.value = res.heroId
    selectedPickedIds.value = [...res.pickedIds]
  } catch (err: any) {
    ElMessage.error(err.response?.data?.error || '加载每日推荐数据失败')
  } finally {
    loadingDaily.value = false
  }
}

const selectedHero = computed<AdminDailyCandidate | null>(() => {
  if (!dailyData.value || !selectedHeroId.value) return null
  return dailyData.value.candidates.find(c => c.id === selectedHeroId.value) || null
})

const selectedPicks = computed<AdminDailyCandidate[]>(() => {
  if (!dailyData.value) return []
  return selectedPickedIds.value
    .map(id => dailyData.value!.candidates.find(c => c.id === id))
    .filter((c): c is AdminDailyCandidate => !!c)
})

const filteredCandidates = computed<AdminDailyCandidate[]>(() => {
  if (!dailyData.value) return []
  const q = candidateSearch.value.trim().toLowerCase()
  if (!q) return dailyData.value.candidates
  return dailyData.value.candidates.filter(c =>
    c.title.toLowerCase().includes(q) || c.author.toLowerCase().includes(q)
  )
})

// 分页切片候选池
const pagedCandidates = computed<AdminDailyCandidate[]>(() => {
  const list = filteredCandidates.value
  const start = (candPage.value - 1) * candPageSize.value
  return list.slice(start, start + candPageSize.value)
})

function isPickSelected(id: number) {
  return selectedPickedIds.value.includes(id)
}

function setAsHero(item: AdminDailyCandidate) {
  selectedHeroId.value = item.id
  selectedPickedIds.value = selectedPickedIds.value.filter(id => id !== item.id)
  ElMessage.success(`已将《${item.title}》设为镇站之宝`)
}

function clearHero() {
  selectedHeroId.value = null
}

function addToPicks(item: AdminDailyCandidate) {
  if (selectedHeroId.value === item.id) {
    ElMessage.warning('该模组已被设为镇站之宝')
    return
  }
  if (selectedPickedIds.value.length >= 12) {
    ElMessage.warning('精选列表上限为 12 个')
    return
  }
  if (!selectedPickedIds.value.includes(item.id)) {
    selectedPickedIds.value.push(item.id)
  }
}

function removePick(id: number) {
  selectedPickedIds.value = selectedPickedIds.value.filter(pid => pid !== id)
}

async function handleSaveDaily() {
  savingDaily.value = true
  try {
    const res = await overrideAdminDaily({
      date: targetDate.value,
      hero_id: selectedHeroId.value,
      picked_ids: selectedPickedIds.value,
    })
    ElMessage.success(res.message || '调度保存成功！')
    await loadDailyData()
  } catch (err: any) {
    ElMessage.error(err.response?.data?.error || '保存推荐调度失败')
  } finally {
    savingDaily.value = false
  }
}

async function handleResetDaily() {
  try {
    await ElMessageBox.confirm('确定恢复当前日期的算法自然轮播吗？', '确认重置', {
      type: 'warning',
    })
  } catch {
    return
  }
  savingDaily.value = true
  try {
    const res = await resetAdminDaily(targetDate.value)
    ElMessage.success(res.message || '已恢复算法自然轮播')
    await loadDailyData()
  } catch (err: any) {
    ElMessage.error(err.response?.data?.error || '重置失败')
  } finally {
    savingDaily.value = false
  }
}

// 3. 加载 Resources
async function loadResources(page = resPage.value) {
  resPage.value = page
  loadingRes.value = true
  try {
    const res = await fetchAdminResources({
      page: resPage.value,
      page_size: resPageSize.value,
      q: resSearch.value.trim() || undefined,
      sort_by: resSort.value,
    })
    resItems.value = res.items
    resTotal.value = res.total
  } catch (err: any) {
    ElMessage.error(err.response?.data?.error || '加载模组列表失败')
  } finally {
    loadingRes.value = false
  }
}

async function confirmDeleteResource(row: AdminResourceItem) {
  try {
    await ElMessageBox.confirm(
      `确定要下架并永久删除模组《${row.title}》吗？这将同步清理所有文件与互动数据！`,
      '高危操作确认',
      { confirmButtonText: '确定删除', cancelButtonText: '取消', type: 'error' }
    )
  } catch {
    return
  }
  try {
    const res = await deleteAdminResource(row.id)
    ElMessage.success(res.message || '已删除模组')
    loadResources()
  } catch (err: any) {
    ElMessage.error(err.response?.data?.error || '删除失败')
  }
}

// 4. 加载 Users
async function loadUsers(page = userPage.value) {
  userPage.value = page
  loadingUsers.value = true
  try {
    const res = await fetchAdminUsers({
      page: userPage.value,
      page_size: userPageSize.value,
      q: userSearch.value.trim() || undefined,
    })
    userItems.value = res.items
    userTotal.value = res.total
  } catch (err: any) {
    ElMessage.error(err.response?.data?.error || '加载用户列表失败')
  } finally {
    loadingUsers.value = false
  }
}

async function confirmDeleteUser(row: AdminUserItem) {
  try {
    await ElMessageBox.confirm(
      `确定要注销用户【${row.username}】吗？该操作不可撤销！`,
      '确认注销',
      { type: 'warning' }
    )
  } catch {
    return
  }
  try {
    const res = await deleteAdminUser(row.id)
    ElMessage.success(res.message || '用户已注销')
    loadUsers()
  } catch (err: any) {
    ElMessage.error(err.response?.data?.error || '注销失败')
  }
}

// 通用格式化
function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return '0 B'
  const k = 1024
  const sizes = ['B', 'KB', 'MB', 'GB']
  const i = Math.floor(Math.log(bytes) / Math.log(k))
  return `${(bytes / Math.pow(k, i)).toFixed(1)} ${sizes[i]}`
}

function formatTime(iso: string): string {
  if (!iso) return ''
  return iso.replace('T', ' ').slice(0, 16)
}

function openExternal(url: string) {
  window.open(url, '_blank')
}
</script>

<style scoped>
.admin-console-page {
  min-height: 100vh;
  background-color: #0f172a;
  color: #f1f5f9;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
}

/* 锁定卡片 */
.lock-wrapper {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 80vh;
  padding: 24px;
}

.lock-card {
  width: 100%;
  max-width: 440px;
  background: #1e293b;
  border: 1px solid #334155;
  border-radius: 16px;
  padding: 36px 32px;
  box-shadow: 0 20px 40px rgba(0, 0, 0, 0.5);
  text-align: center;
}

.lock-badge {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 64px;
  height: 64px;
  border-radius: 50%;
  background: rgba(239, 68, 68, 0.15);
  color: #ef4444;
  margin-bottom: 16px;
}

.lock-title {
  margin: 0 0 8px 0;
  font-size: 22px;
  font-weight: 700;
  color: #f8fafc;
}

.lock-desc {
  margin: 0 0 24px 0;
  font-size: 13px;
  color: #94a3b8;
  line-height: 1.5;
}

.lock-form {
  margin-bottom: 20px;
}

.submit-btn {
  width: 100%;
  font-weight: 600;
  letter-spacing: 2px;
}

.lock-tips {
  font-size: 12px;
  color: #64748b;
  line-height: 1.6;
}

.lock-tips code {
  color: #38bdf8;
  background: #0f172a;
  padding: 2px 6px;
  border-radius: 4px;
}

/* 控制台主框架 */
.console-wrapper {
  display: flex;
  flex-direction: column;
  min-height: 100vh;
}

.console-header {
  height: 64px;
  background: #1e293b;
  border-bottom: 1px solid #334155;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 24px;
}

.header-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.console-logo {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #38bdf8;
  font-size: 18px;
  font-weight: 700;
}

.header-right {
  display: flex;
  align-items: center;
  gap: 10px;
}

.console-main {
  flex: 1;
  padding: 20px 24px 40px;
}

.console-tabs :deep(.el-tabs__item) {
  color: #94a3b8;
  font-size: 15px;
  font-weight: 500;
}

.console-tabs :deep(.el-tabs__item.is-active) {
  color: #38bdf8;
  font-weight: 700;
}

.console-tabs :deep(.el-tabs__active-bar) {
  background-color: #38bdf8;
}

.tab-label {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

/* Metric Cards */
.metric-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 16px;
  margin-bottom: 24px;
}

.metric-card {
  display: flex;
  align-items: center;
  gap: 16px;
  padding: 20px;
  border-radius: 12px;
  background: #1e293b;
  border: 1px solid #334155;
}

.card-icon {
  width: 52px;
  height: 52px;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 24px;
}

.card-users .card-icon { background: rgba(56, 189, 248, 0.15); color: #38bdf8; }
.card-mods .card-icon { background: rgba(34, 197, 94, 0.15); color: #22c55e; }
.card-files .card-icon { background: rgba(245, 158, 11, 0.15); color: #f59e0b; }
.card-interactions .card-icon { background: rgba(236, 72, 153, 0.15); color: #ec4899; }

.card-info .label {
  font-size: 13px;
  color: #94a3b8;
  margin-bottom: 4px;
}

.card-info .value {
  font-size: 20px;
  font-weight: 700;
  color: #f8fafc;
}

/* System Health Card */
.sys-health-card {
  background: #1e293b !important;
  border: 1px solid #334155 !important;
  border-radius: 12px;
  margin-bottom: 24px;
  color: #f8fafc;
}

.card-header-flex {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.card-header-flex .title {
  font-weight: 600;
  font-size: 15px;
  color: #f8fafc;
}

.health-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
  gap: 20px;
}

.health-item .item-title {
  font-size: 13px;
  color: #94a3b8;
  margin-bottom: 6px;
}

.health-item .item-desc {
  display: flex;
  align-items: center;
  gap: 8px;
}

.sub-text {
  font-size: 12px;
  color: #64748b;
}

/* Activity Row */
.activity-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 20px;
}

@media (max-width: 900px) {
  .activity-row {
    grid-template-columns: 1fr;
  }
}

.activity-card {
  background: #1e293b !important;
  border: 1px solid #334155 !important;
  border-radius: 12px;
}

.feed-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.feed-item {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 8px 0;
  border-bottom: 1px solid #334155;
}

.feed-item:last-child {
  border-bottom: none;
}

.feed-info {
  flex: 1;
  min-width: 0;
}

.feed-name {
  font-size: 14px;
  font-weight: 600;
  color: #f1f5f9;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.feed-name-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.feed-author {
  font-size: 12px;
  color: #94a3b8;
}

.feed-sub {
  font-size: 12px;
  color: #64748b;
  margin-top: 2px;
}

.mod-thumb {
  width: 44px;
  height: 44px;
  border-radius: 6px;
  object-fit: cover;
  background: #0f172a;
}

/* Daily Panel */
.daily-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px;
  background: #1e293b;
  border: 1px solid #334155;
  border-radius: 10px;
  margin-bottom: 20px;
}

.toolbar-left, .toolbar-right {
  display: flex;
  align-items: center;
  gap: 12px;
}

.toolbar-left .label {
  font-size: 14px;
  color: #94a3b8;
}

.daily-layout {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 20px;
}

@media (max-width: 1024px) {
  .daily-layout {
    grid-template-columns: 1fr;
  }
}

.section-box {
  background: #1e293b;
  border: 1px solid #334155;
  border-radius: 12px;
  padding: 18px;
  margin-bottom: 20px;
}

.section-box.full-height {
  height: calc(100% - 20px);
  margin-bottom: 0;
}

.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 14px;
}

.sec-title {
  font-size: 15px;
  font-weight: 600;
  color: #f8fafc;
}

.sec-hint {
  font-size: 12px;
  color: #64748b;
}

.hero-selected-card {
  display: flex;
  gap: 16px;
  background: #0f172a;
  border: 1px solid #38bdf8;
  border-radius: 10px;
  padding: 14px;
}

.hero-img {
  width: 110px;
  height: 75px;
  border-radius: 8px;
  object-fit: cover;
}

.hero-body {
  flex: 1;
}

.hero-title {
  font-size: 16px;
  font-weight: 700;
  color: #f8fafc;
}

.hero-meta {
  font-size: 13px;
  color: #94a3b8;
  margin: 4px 0 10px 0;
}

.hero-empty-box, .picks-empty {
  padding: 24px;
  text-align: center;
  color: #64748b;
  font-size: 13px;
  background: #0f172a;
  border-radius: 8px;
}

.picks-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
  gap: 10px;
}

.pick-item-card {
  display: flex;
  align-items: center;
  gap: 8px;
  background: #0f172a;
  border: 1px solid #334155;
  border-radius: 8px;
  padding: 8px;
}

.pick-img {
  width: 40px;
  height: 40px;
  border-radius: 4px;
  object-fit: cover;
}

.pick-info {
  flex: 1;
  min-width: 0;
}

.pick-title {
  font-size: 13px;
  font-weight: 600;
  color: #f1f5f9;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.pick-sub {
  font-size: 11px;
  color: #64748b;
}

.candidate-scroll-list {
  max-height: 520px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.candidate-row {
  display: flex;
  align-items: center;
  gap: 10px;
  background: #0f172a;
  border: 1px solid #334155;
  border-radius: 8px;
  padding: 8px 12px;
}

.cand-thumb {
  width: 44px;
  height: 44px;
  border-radius: 6px;
  object-fit: cover;
}

.cand-details {
  flex: 1;
  min-width: 0;
}

.cand-name {
  font-size: 13px;
  font-weight: 600;
  color: #f1f5f9;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.cand-sub {
  font-size: 11px;
  color: #64748b;
  margin-top: 2px;
}

.cand-btns {
  display: flex;
  gap: 6px;
}

.cand-pagination {
  margin-top: 12px;
  display: flex;
  justify-content: center;
}

/* Resources & Users Tables */
.table-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16px;
}

.filter-left {
  display: flex;
  align-items: center;
  gap: 12px;
}

.total-text {
  font-size: 13px;
  color: #94a3b8;
}

.table-cover {
  width: 50px;
  height: 50px;
  border-radius: 6px;
  object-fit: cover;
  background: #0f172a;
}

.table-title {
  font-weight: 600;
  color: #f1f5f9;
}

.table-slug {
  font-size: 11px;
  color: #64748b;
}

.data-tag {
  font-size: 12px;
  color: #94a3b8;
  line-height: 1.5;
}

.pagination-bar {
  display: flex;
  justify-content: flex-end;
  margin-top: 20px;
}

/* Config Guide */
.guide-card {
  background: #1e293b !important;
  border: 1px solid #334155 !important;
  border-radius: 12px;
  color: #f8fafc;
}

.guide-body {
  line-height: 1.7;
  font-size: 14px;
  color: #cbd5e1;
}

.code-block {
  margin: 16px 0;
  background: #0f172a;
  border: 1px solid #334155;
  border-radius: 8px;
  padding: 16px;
}

.block-label {
  font-size: 12px;
  color: #38bdf8;
  margin-bottom: 8px;
  font-weight: 600;
}

.code-block pre {
  margin: 0;
  font-family: Consolas, monospace;
  color: #a5f3fc;
}

.guide-body ul {
  padding-left: 20px;
}

.guide-body li {
  margin-bottom: 8px;
}

.loading-box {
  padding: 40px;
}
.header-actions-inline {
  display: inline-flex;
  align-items: center;
  gap: 10px;
}

/* Analytics Dashboard */
.clickable-card {
  cursor: pointer;
  transition: transform 0.16s ease, border-color 0.16s ease;
}
.clickable-card:hover {
  transform: translateY(-2px);
  border-color: #38bdf8 !important;
}
.card-today-dl .card-icon {
  background: rgba(6, 182, 212, 0.18);
  color: #22d3ee;
}
.card-today-ip .card-icon {
  background: rgba(16, 185, 129, 0.18);
  color: #34d399;
}

.analytics-panel {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.analytics-content {
  display: flex;
  flex-direction: column;
  gap: 18px;
}
.analytics-kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(230px, 1fr));
  gap: 14px;
}
.kpi-card {
  background: #1e293b;
  border: 1px solid #334155;
  border-radius: 12px;
  padding: 16px 18px;
  border-left: 4px solid #38bdf8;
}
.kpi-cyan { border-left-color: #22d3ee; }
.kpi-emerald { border-left-color: #34d399; }
.kpi-violet { border-left-color: #a78bfa; }
.kpi-amber { border-left-color: #fbbf24; }
.kpi-blue { border-left-color: #60a5fa; }
.kpi-slate { border-left-color: #94a3b8; }

.kpi-label {
  font-size: 12px;
  color: #94a3b8;
  margin-bottom: 6px;
}
.kpi-val {
  font-size: 26px;
  font-weight: 700;
  color: #f8fafc;
  line-height: 1.2;
}
.kpi-sub {
  font-size: 12px;
  color: #64748b;
  margin-top: 6px;
}

.analytics-card {
  background: #1e293b !important;
  border: 1px solid #334155 !important;
  border-radius: 12px;
  color: #f8fafc;
}
.chart-legend {
  display: flex;
  gap: 18px;
  margin-bottom: 12px;
  font-size: 12px;
  color: #cbd5e1;
}
.inline-legend {
  margin-bottom: 0;
}
.legend-item {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}
.dot {
  display: inline-block;
  width: 10px;
  height: 10px;
  border-radius: 3px;
}
.dot-cyan { background: #22d3ee; }
.dot-emerald { background: #34d399; }
.dot-blue { background: #60a5fa; }
.dot-amber { background: #fbbf24; }

.hourly-chart,
.trend-chart {
  display: flex;
  align-items: flex-end;
  gap: 6px;
  height: 190px;
  padding: 12px 6px 4px;
  background: #0f172a;
  border-radius: 10px;
  border: 1px solid #334155;
  overflow-x: auto;
}
.hour-col,
.trend-col {
  flex: 1 1 0;
  min-width: 28px;
  height: 100%;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: flex-end;
  gap: 4px;
}
.trend-col {
  min-width: 44px;
  cursor: pointer;
  padding: 2px 3px;
  border-radius: 6px;
}
.trend-col:hover,
.trend-col.is-selected {
  background: rgba(56, 189, 248, 0.12);
}
.bar-val-top {
  font-size: 10px;
  color: #94a3b8;
  min-height: 14px;
  white-space: nowrap;
}
.bar-pair {
  width: 100%;
  flex: 1;
  display: flex;
  align-items: flex-end;
  justify-content: center;
  gap: 2px;
}
.trend-pair {
  gap: 4px;
}
.bar {
  width: 42%;
  max-width: 14px;
  border-radius: 3px 3px 0 0;
  transition: height 0.25s ease;
}
.bar-cyan { background: linear-gradient(180deg, #22d3ee, #0284c7); }
.bar-emerald { background: linear-gradient(180deg, #34d399, #059669); }
.bar-blue { background: linear-gradient(180deg, #60a5fa, #2563eb); }
.bar-amber { background: linear-gradient(180deg, #fbbf24, #d97706); }

.bar-label {
  font-size: 11px;
  color: #64748b;
  white-space: nowrap;
}

.empty-hint {
  padding: 28px 0;
  text-align: center;
  color: #64748b;
  font-size: 13px;
}
.rank-badge {
  width: 22px;
  height: 22px;
  border-radius: 6px;
  background: #334155;
  color: #cbd5e1;
  font-size: 12px;
  font-weight: 700;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
}
.rank-1 { background: #f59e0b; color: #0f172a; }
.rank-2 { background: #94a3b8; color: #0f172a; }
.rank-3 { background: #b45309; color: #f8fafc; }

.feature-list {
  display: flex;
  flex-direction: column;
  gap: 12px;
}
.feature-row {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.feature-head {
  display: flex;
  justify-content: space-between;
  font-size: 13px;
}
.feature-name {
  color: #f1f5f9;
  font-weight: 600;
}
.feature-meta {
  color: #94a3b8;
  font-size: 12px;
}
.feature-bar-bg {
  height: 8px;
  background: #0f172a;
  border-radius: 999px;
  overflow: hidden;
}
.feature-bar-fill {
  height: 100%;
  background: linear-gradient(90deg, #0ea5e9, #34d399);
  border-radius: 999px;
  transition: width 0.25s ease;
}

.mini-dark-table {
  --el-table-bg-color: transparent;
  --el-table-tr-bg-color: transparent;
  --el-table-header-bg-color: #0f172a;
  --el-table-row-hover-bg-color: rgba(56, 189, 248, 0.08);
  --el-table-border-color: #334155;
  --el-table-text-color: #cbd5e1;
  --el-table-header-text-color: #94a3b8;
}
</style>
