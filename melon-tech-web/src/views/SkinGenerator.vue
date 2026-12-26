<template>
  <div class="skin-page">
    <div class="page-header">
      <div>
        <h2>甜瓜人皮肤生成器 · .melmod</h2>
        <p class="desc">
          上传角色拆解图或全身立绘，自动抠图拆件、生成肌肉与骨骼解剖层及武器抓取点，一键打包甜瓜游乐场 Living 生物模组。
        </p>
      </div>
      <el-segmented v-model="activeTab" :options="tabOptions" size="default" />
    </div>

    <!-- TAB 1: 转换工作台 -->
    <div v-show="activeTab === 'converter'" class="workspace">
      <el-row :gutter="20">
        <!-- 左侧参数面板 -->
        <el-col :xs="24" :md="9" :lg="8">
          <el-card shadow="hover" class="panel-card">
            <template #header>
              <div class="card-head">
                <span>1. 上传角色图片与参数</span>
                <el-tag size="small" type="success" effect="plain">convertVersion 2</el-tag>
              </div>
            </template>

            <!-- 拖拽/粘贴上传区 -->
            <div
              class="dropzone"
              :class="{ dragover: isDragging, 'has-file': !!pickedFile }"
              @click="triggerFileInput"
              @dragover.prevent="isDragging = true"
              @dragleave.prevent="isDragging = false"
              @drop.prevent="onDropFile"
            >
              <input
                ref="fileInputRef"
                type="file"
                accept="image/png,image/jpeg,image/webp,image/bmp"
                hidden
                @change="onFileChange"
              />
              <template v-if="sourcePreviewUrl">
                <img :src="sourcePreviewUrl" alt="源图预览" class="source-thumb" />
                <div class="file-meta">
                  <span class="file-name">{{ pickedFile?.name }}</span>
                  <span class="file-size">{{ formatBytes(pickedFile?.size || 0) }} · 点击替换</span>
                </div>
              </template>
              <template v-else>
                <el-icon class="upload-icon"><UploadFilled /></el-icon>
                <div class="drop-title">点击、拖拽或 Ctrl+V 粘贴图片</div>
                <div class="drop-sub">支持 6 列拆解图（推荐）或单张全身立绘 · PNG / JPG / WEBP</div>
              </template>
            </div>

            <el-form label-position="top" size="default" @submit.prevent>
              <el-form-item label="模组显示名称 (Name)">
                <el-input
                  v-model="opts.name"
                  placeholder="例如：Cyber Soldier / 机甲骑士"
                  clearable
                />
              </el-form-item>

              <el-row :gutter="12">
                <el-col :span="12">
                  <el-form-item label="切分模式">
                    <el-select v-model="opts.mode" style="width: 100%">
                      <el-option label="自动检测 (推荐)" value="auto" />
                      <el-option label="6 列拆解图" value="sheet" />
                      <el-option label="单张全身立绘" value="standing" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :span="12">
                  <el-form-item label="贴图清晰度">
                    <el-select v-model="opts.res_mode" style="width: 100%">
                      <el-option label="HD 高清 (推荐 · 精致像素)" value="hd" />
                      <el-option label="甜瓜粗像素风 (~1.3x)" value="melon" />
                      <el-option label="原版极低像素 (STD 1x)" value="std" />
                      <el-option label="Native 原图尺寸" value="native" />
                    </el-select>
                  </el-form-item>
                </el-col>
              </el-row>

              <el-row :gutter="12">
                <el-col :span="12">
                  <el-form-item label="背景抠除">
                    <el-select v-model="opts.bg_hint" style="width: 100%">
                      <el-option label="自动识别边框" value="auto" />
                      <el-option label="纯白背景" value="white" />
                      <el-option label="纯黑背景" value="black" />
                      <el-option label="纯绿幕" value="green" />
                    </el-select>
                  </el-form-item>
                </el-col>
                <el-col :span="12">
                  <el-form-item :label="`抠图容差 (${opts.tolerance})`">
                    <el-slider v-model="opts.tolerance" :min="5" :max="80" />
                  </el-form-item>
                </el-col>
              </el-row>

              <el-form-item :label="`体型宽度倍率 · 防压扁/调胖瘦 (${opts.width_scale.toFixed(2)}×)`">
                <el-slider v-model="opts.width_scale" :min="0.75" :max="1.45" :step="0.05" />
              </el-form-item>

              <!-- 自主调节任意部位大小 -->
              <el-collapse v-model="partPanelOpen" class="part-scale-collapse">
                <el-collapse-item name="parts">
                  <template #title>
                    <div class="part-collapse-title">
                      <span class="part-collapse-label">部位大小微调（单部位 / 联动）</span>
                      <div class="part-collapse-right">
                        <el-tag v-if="modifiedPartEntries.length" size="small" type="warning" effect="plain">
                          已调 {{ modifiedPartEntries.length }} 项
                        </el-tag>
                        <span class="expand-hint">
                          {{ partPanelOpen.includes('parts') ? '点击收起' : '点击展开' }}
                        </span>
                      </div>
                    </div>
                  </template>

                  <div class="part-scale-body">
                    <div class="part-select-row">
                      <el-select v-model="selectedPartTarget" size="small" style="flex: 1">
                        <el-option-group label="快捷联动分组">
                          <el-option
                            v-for="g in partGroups"
                            :key="g.value"
                            :label="g.label"
                            :value="g.value"
                          />
                        </el-option-group>
                        <el-option-group label="单个精确部位 (14 部件)">
                          <el-option
                            v-for="p in singlePartOptions"
                            :key="p.value"
                            :label="p.label"
                            :value="p.value"
                          />
                        </el-option-group>
                      </el-select>
                      <el-button size="small" text type="primary" @click="resetCurrentTarget">
                        重置当前
                      </el-button>
                    </div>

                    <div class="part-slider-item">
                      <div class="slider-head">
                        <span>整体缩放</span>
                        <span class="slider-val">{{ currentUniformScale.toFixed(2) }}×</span>
                      </div>
                      <el-slider
                        :model-value="currentUniformScale"
                        :min="0.5"
                        :max="2.0"
                        :step="0.05"
                        size="small"
                        @update:model-value="onUniformScaleChange"
                      />
                    </div>

                    <el-row :gutter="10">
                      <el-col :span="12">
                        <div class="part-slider-item">
                          <div class="slider-head">
                            <span>宽度 (W)</span>
                            <span class="slider-val">{{ currentPartScale.w.toFixed(2) }}×</span>
                          </div>
                          <el-slider
                            :model-value="currentPartScale.w"
                            :min="0.5"
                            :max="2.0"
                            :step="0.05"
                            size="small"
                            @update:model-value="(v: number | number[]) => setTargetAxis('w', Number(v))"
                          />
                        </div>
                      </el-col>
                      <el-col :span="12">
                        <div class="part-slider-item">
                          <div class="slider-head">
                            <span>高度 (H)</span>
                            <span class="slider-val">{{ currentPartScale.h.toFixed(2) }}×</span>
                          </div>
                          <el-slider
                            :model-value="currentPartScale.h"
                            :min="0.5"
                            :max="2.0"
                            :step="0.05"
                            size="small"
                            @update:model-value="(v: number | number[]) => setTargetAxis('h', Number(v))"
                          />
                        </div>
                      </el-col>
                    </el-row>

                    <div v-if="modifiedPartEntries.length" class="modified-tags-wrap">
                      <div class="modified-tags-head">
                        <span>已调整部位：</span>
                        <el-button size="small" text type="danger" @click="resetAllPartScales">
                          全部还原
                        </el-button>
                      </div>
                      <div class="modified-tags">
                        <el-tag
                          v-for="item in modifiedPartEntries"
                          :key="item.key"
                          size="small"
                          closable
                          type="info"
                          @click="selectedPartTarget = item.key"
                          @close="clearPartScale(item.key)"
                        >
                          {{ item.label }} {{ item.text }}
                        </el-tag>
                      </div>
                    </div>
                  </div>
                </el-collapse-item>
              </el-collapse>

              <el-form-item label="血液颜色 (Blood Color)">
                <div class="blood-row">
                  <button
                    v-for="swatch in bloodSwatches"
                    :key="swatch.hex"
                    type="button"
                    class="color-swatch"
                    :class="{ active: opts.blood_color.toLowerCase() === swatch.hex.toLowerCase() }"
                    :style="{ background: swatch.hex }"
                    :title="swatch.label"
                    @click="opts.blood_color = swatch.hex"
                  />
                  <el-color-picker v-model="opts.blood_color" size="small" />
                </div>
              </el-form-item>

              <el-form-item label="细节与关节优化">
                <div class="toggles-grid">
                  <el-checkbox v-model="opts.neck_bridge">颈领无缝补平</el-checkbox>
                  <el-checkbox v-model="opts.hip_fill">下摆胯部衬底</el-checkbox>
                  <el-checkbox v-model="opts.crisp_alpha">锐化透明边缘</el-checkbox>
                  <el-checkbox v-model="opts.flip_horizontal">水平镜像翻转</el-checkbox>
                  <el-checkbox v-model="opts.pixel_art_nearest">像素邻近采样</el-checkbox>
                </div>
              </el-form-item>

              <div class="action-buttons">
                <el-button
                  type="primary"
                  size="large"
                  :disabled="!pickedFile"
                  :loading="converting"
                  class="flex-1"
                  @click="runConvert"
                >
                  <el-icon class="el-icon--left"><MagicStick /></el-icon>
                  {{ result ? '重新生成预览' : '开始转换' }}
                </el-button>
                <el-button
                  type="success"
                  size="large"
                  :disabled="!result || converting"
                  class="flex-1"
                  @click="downloadMelmod"
                >
                  <el-icon class="el-icon--left"><Download /></el-icon>
                  下载 .melmod
                </el-button>
              </div>
            </el-form>

            <el-alert v-if="errorMsg" type="error" :title="errorMsg" :closable="false" class="mt-12" />
          </el-card>
        </el-col>

        <!-- 右侧预览面板 -->
        <el-col :xs="24" :md="15" :lg="16">
          <el-card shadow="hover" class="panel-card preview-card">
            <template #header>
              <div class="card-head wrap">
                <span>2. 拼装与解剖预览</span>
                <div class="preview-controls">
                  <el-radio-group v-model="previewView" size="small">
                    <el-radio-button value="assembled">组装预览</el-radio-button>
                    <el-radio-button value="anatomy">三层解剖</el-radio-button>
                    <el-radio-button value="parts">14 部件切片</el-radio-button>
                  </el-radio-group>
                  <el-button
                    v-if="result && previewView !== 'parts'"
                    size="small"
                    plain
                    @click="downloadCurrentPreview"
                  >
                    保存预览图
                  </el-button>
                </div>
              </div>
            </template>

            <div v-loading="converting" element-loading-text="正在抠图、拆件并生成解剖层..." class="preview-stage">
              <template v-if="!result">
                <div class="empty-stage">
                  <div class="empty-emoji">🍈</div>
                  <p class="empty-title">在左侧上传图片后，这里将实时呈现组装效果</p>
                  <p class="empty-sub">
                    还没有角色拆解图？点击右上角切换到「AI 垫图 & 提示词」，下载标准 2D 像素侧面剪影垫图即可用 AI 一键生成！
                  </p>
                  <el-button type="primary" plain size="small" @click="activeTab = 'prompts'">
                    前往获取标准垫图与提示词
                  </el-button>
                </div>
              </template>

              <template v-else>
                <div v-if="previewView === 'assembled'" class="img-stage">
                  <img :src="result.previewPng" alt="组装预览" class="preview-img" />
                </div>

                <div v-else-if="previewView === 'anatomy'" class="img-stage">
                  <img :src="result.anatomyPng" alt="三层解剖预览" class="preview-img" />
                  <div class="anatomy-legend">
                    <span>从左到右：外观皮肤层</span>
                    <span>·</span>
                    <span>受损肌肉层 (secondTextures)</span>
                    <span>·</span>
                    <span>内部骨骼层 (thirdTextures)</span>
                  </div>
                </div>

                <div v-else class="parts-grid">
                  <div v-for="part in result.parts" :key="part.name" class="part-tile">
                    <div class="part-img-box">
                      <img :src="part.dataUrl" :alt="part.name" class="part-img" />
                    </div>
                    <div class="part-label">{{ part.label }}</div>
                    <div class="part-dim">{{ part.name }} · {{ part.width }}×{{ part.height }}</div>
                  </div>
                </div>
              </template>
            </div>

            <div class="status-bar">
              <div class="status-left">
                <template v-if="result">
                  <el-tag size="small" type="success" effect="plain">
                    {{ result.detectedMode === 'sheet' ? `拆解图模式 (${result.detectedColumns} 列)` : '单张立绘模式' }}
                  </el-tag>
                  <span class="status-text">
                    文件：<strong>{{ result.filename }}</strong> ({{ formatBytes(result.size) }}<template v-if="result.globalPpu"> · 统一 PPU {{ result.globalPpu }}</template>)
                  </span>
                </template>
                <span v-else class="status-text">等待上传图片...</span>
              </div>
              <div class="status-right">
                <img v-if="result?.iconPng" :src="result.iconPng" alt="模组图标" class="mini-icon" title="37×32 游戏内卡片图标" />
                <span class="status-meta">14 部件 · 肌肉/骨骼层 · 武器抓取点</span>
              </div>
            </div>
          </el-card>
        </el-col>
      </el-row>
    </div>

    <!-- TAB 2: AI 生图垫图与提示词 -->
    <div v-show="activeTab === 'prompts'" class="prompts-section">
      <el-row :gutter="20">
        <el-col :xs="24" :md="11">
          <el-card shadow="hover" class="panel-card">
            <template #header>
              <div class="card-head wrap">
                <span>{{ templateVersion === 'v2' ? '标准 2D 像素侧面剪影垫图 (1024×576)' : 'V3 原版甜瓜粗像素风垫图 (1024×576)' }}</span>
                <div class="template-actions">
                  <el-radio-group v-model="templateVersion" size="small">
                    <el-radio-button value="v2">标准剪影 (推荐)</el-radio-button>
                    <el-radio-button value="v3">V3 甜瓜风</el-radio-button>
                  </el-radio-group>
                  <el-radio-group v-model="templateView" size="small">
                    <el-radio-button value="clean">纯净垫图</el-radio-button>
                    <el-radio-button value="labeled">标注说明</el-radio-button>
                  </el-radio-group>
                  <a :href="getSkinTemplateUrl(templateView, true, templateVersion)" :download="templateDownloadName">
                    <el-button type="primary" size="small">下载 PNG</el-button>
                  </a>
                </div>
              </div>
            </template>

            <div class="template-box">
              <img :src="getSkinTemplateUrl(templateView, false, templateVersion)" alt="AI 垫图" class="template-img" />
            </div>

            <p v-if="templateVersion === 'v2'" class="template-tip">
              经实测出图率最高的标准 6 列侧面剪影垫图：纯白背景、全朝右 90° 侧面视角、显式手肘/膝盖切分缝隙、柔和灰素体无粗黑方框干扰，直接上传给豆包 / ChatGPT / Midjourney / SD 即可！
            </p>
            <p v-else class="template-tip">
              V3 甜瓜风垫图把原版绿色甜瓜人拆成标准 6 列，适合想生成偏粗颗粒复古甜瓜像素风的角色。
            </p>

            <el-divider />

            <h4 class="sub-heading">14 个身体部件规格参考</h4>
            <el-table :data="partSpecRows" size="small" stripe border>
              <el-table-column prop="part" label="部件" min-width="110" />
              <el-table-column prop="melon" label="甜瓜风" width="75" />
              <el-table-column prop="hd" label="HD 3x" width="75" />
              <el-table-column prop="note" label="说明" min-width="110" />
            </el-table>
          </el-card>
        </el-col>

        <el-col :xs="24" :md="13">
          <el-card shadow="hover" class="panel-card">
            <template #header>
              <div class="card-head">
                <span>中文通用提示词（豆包 / ChatGPT / Gemini）</span>
                <el-button size="small" type="primary" plain @click="copyText(cnPrompt)">
                  <el-icon class="el-icon--left"><CopyDocument /></el-icon>
                  复制提示词
                </el-button>
              </div>
            </template>
            <pre class="prompt-code">{{ cnPrompt }}</pre>

            <el-divider />

            <div class="card-head mb-10">
              <span>英文通用提示词（Midjourney v6 / Flux / SD）</span>
              <el-button size="small" type="primary" plain @click="copyText(enPrompt)">
                <el-icon class="el-icon--left"><CopyDocument /></el-icon>
                复制提示词
              </el-button>
            </div>
            <pre class="prompt-code">{{ enPrompt }}</pre>

            <el-divider />

            <div class="usage-tips">
              <h4>出图与导入小贴士</h4>
              <ol>
                <li>先下载左侧「纯净垫图」，上传到任意 AI 绘画工具并粘贴上方提示词，将【角色名称】与【外观特征】替换为你想要的角色。</li>
                <li>生成后回到「转换工作台」上传图片，检查「组装预览」与「14 部件切片」，确认无误后点击下载 <code>.melmod</code>。</li>
                <li>将下载的 <code>.melmod</code> 文件放入甜瓜游乐场的 <code>Mods</code> 目录（或游戏内 Mod 管理器导入）即可游玩。</li>
              </ol>
            </div>
          </el-card>
        </el-col>
      </el-row>
    </div>
  </div>
</template>

<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { UploadFilled, Download, MagicStick, CopyDocument } from '@element-plus/icons-vue'
import {
  convertImageToSkin,
  getSkinTemplateUrl,
  type PartScaleValue,
  type SkinConvertOptions,
  type SkinConvertResponse,
} from '../api/skin'

const activeTab = ref<'converter' | 'prompts'>('converter')
const tabOptions = [
  { label: '转换工作台', value: 'converter' },
  { label: 'AI 垫图 & 提示词', value: 'prompts' },
]

const fileInputRef = ref<HTMLInputElement | null>(null)
const pickedFile = ref<File | null>(null)
const sourcePreviewUrl = ref<string>('')
const isDragging = ref(false)
const converting = ref(false)
const errorMsg = ref('')
const result = ref<SkinConvertResponse | null>(null)
const previewView = ref<'assembled' | 'anatomy' | 'parts'>('assembled')
const templateVersion = ref<'v2' | 'v3'>('v2')
const templateView = ref<'clean' | 'labeled'>('clean')

const templateDownloadName = computed(() => {
  if (templateVersion.value === 'v2') {
    return templateView.value === 'labeled' ? 'ai_template_v2_labeled.png' : 'ai_template_v2_clean.png'
  }
  return templateView.value === 'labeled' ? 'ai_template_v3_melon_labeled.png' : 'ai_template_v3_melon_clean.png'
})

const opts = reactive<SkinConvertOptions>({
  name: 'Custom Character',
  mode: 'auto',
  res_mode: 'hd',
  bg_hint: 'auto',
  tolerance: 28,
  blood_color: '#d91f1f',
  width_scale: 1.0,
  flip_horizontal: false,
  pixel_art_nearest: false,
  crisp_alpha: true,
  neck_bridge: true,
  hip_fill: true,
})

// 部位大小微调状态
const partPanelOpen = ref<string[]>([])
const selectedPartTarget = ref<string>('Head')
const partScales = reactive<Record<string, PartScaleValue>>({})

const partGroups: { value: string; label: string; keys: string[] }[] = [
  { value: 'group:torso', label: '整个躯干（上/中/下躯干）', keys: ['UpperBody', 'MiddleBody', 'LowerBody'] },
  { value: 'group:arms', label: '双臂整体（前/后上臂与手臂）', keys: ['ArmF', 'HandF', 'ArmB', 'HandB'] },
  { value: 'group:legs', label: '双腿整体（前/后大腿与小腿）', keys: ['LegF', 'LowerLegF', 'LegB', 'LowerLegB'] },
  { value: 'group:feet', label: '双脚整体（前/后脚）', keys: ['FootF', 'FootB'] },
]

const singlePartOptions: { value: string; label: string }[] = [
  { value: 'Head', label: '头部 (Head)' },
  { value: 'UpperBody', label: '上躯干 (UpperBody)' },
  { value: 'MiddleBody', label: '中躯干 (MiddleBody)' },
  { value: 'LowerBody', label: '下躯干 (LowerBody)' },
  { value: 'ArmF', label: '前上臂 (ArmF)' },
  { value: 'HandF', label: '前手臂 (HandF)' },
  { value: 'ArmB', label: '后上臂 (ArmB)' },
  { value: 'HandB', label: '后手臂 (HandB)' },
  { value: 'LegF', label: '前大腿 (LegF)' },
  { value: 'LowerLegF', label: '前小腿 (LowerLegF)' },
  { value: 'FootF', label: '前脚 (FootF)' },
  { value: 'LegB', label: '后大腿 (LegB)' },
  { value: 'LowerLegB', label: '后小腿 (LowerLegB)' },
  { value: 'FootB', label: '后脚 (FootB)' },
]

const partLabelMap: Record<string, string> = Object.fromEntries(
  singlePartOptions.map((p) => [p.value, p.label.split(' ')[0] || p.value])
)

function resolveTargetKeys(target: string): string[] {
  const grp = partGroups.find((g) => g.value === target)
  return grp ? grp.keys : [target]
}

const currentPartScale = computed<PartScaleValue>(() => {
  const keys = resolveTargetKeys(selectedPartTarget.value)
  const first = partScales[keys[0] || 'Head']
  return first ? { w: first.w, h: first.h } : { w: 1.0, h: 1.0 }
})

const currentUniformScale = computed<number>(() => {
  const cur = currentPartScale.value
  return Number(((cur.w + cur.h) / 2).toFixed(2))
})

function applyScaleToKeys(keys: string[], w: number, h: number) {
  const cw = Number(Math.max(0.5, Math.min(2.0, w)).toFixed(2))
  const ch = Number(Math.max(0.5, Math.min(2.0, h)).toFixed(2))
  for (const k of keys) {
    if (Math.abs(cw - 1.0) < 0.005 && Math.abs(ch - 1.0) < 0.005) {
      delete partScales[k]
    } else {
      partScales[k] = { w: cw, h: ch }
    }
  }
}

function onUniformScaleChange(val: number | number[]) {
  const v = Number(val)
  applyScaleToKeys(resolveTargetKeys(selectedPartTarget.value), v, v)
}

function setTargetAxis(axis: 'w' | 'h', val: number) {
  const keys = resolveTargetKeys(selectedPartTarget.value)
  const cur = currentPartScale.value
  applyScaleToKeys(keys, axis === 'w' ? val : cur.w, axis === 'h' ? val : cur.h)
}

function resetCurrentTarget() {
  for (const k of resolveTargetKeys(selectedPartTarget.value)) {
    delete partScales[k]
  }
}

function clearPartScale(key: string) {
  delete partScales[key]
}

function resetAllPartScales() {
  for (const k of Object.keys(partScales)) {
    delete partScales[k]
  }
}

const modifiedPartEntries = computed(() =>
  Object.entries(partScales).map(([key, val]) => ({
    key,
    label: partLabelMap[key] || key,
    text: Math.abs(val.w - val.h) < 0.005 ? `${val.w.toFixed(2)}×` : `${val.w.toFixed(2)}×${val.h.toFixed(2)}`,
  }))
)

const bloodSwatches = [
  { label: '红色', hex: '#d91f1f' },
  { label: '甜瓜绿', hex: '#59cc38' },
  { label: '蓝色', hex: '#2e8cf2' },
  { label: '金色', hex: '#f2c740' },
  { label: '紫色', hex: '#9e38d9' },
  { label: '黑色', hex: '#1a1a1f' },
  { label: '白色', hex: '#f0f0f5' },
]

const partSpecRows = [
  { part: 'Head', melon: '24×24', hd: '56×56', note: '头部（紧凑平底颈部）' },
  { part: 'Upper / MiddleBody', melon: '26×27', hd: '60×64', note: '胸肩与腰腹（共享水平对齐）' },
  { part: 'LowerBody', melon: '26×24', hd: '60×57', note: '骨盆与下摆' },
  { part: 'ArmB / ArmF', melon: '6×19', hd: '13×45', note: '前后上臂' },
  { part: 'HandB / HandF', melon: '7×19', hd: '15×45', note: '前后手臂（含武器抓取点）' },
  { part: 'Leg / LowerLeg', melon: '7×19', hd: '16×45', note: '前后大腿与小腿' },
  { part: 'FootB / FootF', melon: '11×6', hd: '24×13', note: '朝右的侧面脚部/鞋靴' },
]

const cnPrompt = `请严格保持我上传参考图的 6 列位置、比例、纯白背景和留白缝隙不变，把图中的灰色素体替换绘制成 2D 游戏像素风格的【角色名称，如：赛博朋克刺客 / 机甲骑士】角色部件拆解图（Sprite Sheet）：

【核心视角与画风要求 - 严格遵守】：
1. 全身统一「朝右的 90° 纯侧面视角（Side Profile Facing Right）」：
   - ★最关键要求：第 3 列躯干也必须是「朝右的侧面视角」（后背在左、前胸和衣领在右、衣摆自然垂落），严禁把躯干画成左右对称的正面胸口！
   - 躯干是一整块连贯服装，不要在胸腰之间画生硬的黑横线切断衣服。
2. 头部严格紧凑收口：
   - 第 1 列头部朝右，带清晰的脖子底座。
   - ★硬性要求：头下端/颈部以下严禁画任何垂落物体（不要垂到腰部的长发、长围巾或披肩飘带），发尾在颈部利落收口。
3. 四肢结构与间隙：
   - 第 2、4 列左右臂垂直向下伸直，严格保留手肘处的纯白水平缝隙，手掌朝右。
   - 第 5、6 列双腿垂直伸直，严格保留膝盖处的纯白水平缝隙，鞋尖朝右。
4. 画风与背景：
   - 统一精致的 2D 游戏像素画风格（内外像素颗粒感一致，不要“极粗黑方框外面包高清矢量图”的割裂感）。
   - 纯白色背景（#FFFFFF），无阴影、无渐变、无文字、无透视倾斜。`

const enPrompt = `2D pixel art character sprite sheet for 2D ragdoll game, restyle the gray mannequin into [CHARACTER DESCRIPTION], strictly keeping the exact 6-column separated layout, proportions, and white gaps on a pure solid white background (#FFFFFF). ALL parts strictly in 90-degree RIGHT-FACING SIDE PROFILE view: (column 1 compact right-facing head with neck base, hair ending cleanly above neck with NO long dangling hair:1.4), (column 2 straight vertical left arm with elbow gap), (column 3 RIGHT-FACING SIDE-PROFILE TORSO with back on left and chest/collar on right, continuous clothing with no horizontal cut lines:1.4), (column 4 straight vertical right arm with elbow gap), (column 5 & 6 straight vertical legs with knee gaps and right-facing boots). Consistent crisp refined 2D game pixel art throughout both outlines and inner details, flat 2D game asset, no shadows, no text --ar 16:9 --no front view torso, symmetrical chest, facing camera, horizontal black cut lines on torso, thick chunky black border frame, long trailing hair below neck, dangling scarf, bent elbows, 3d, perspective, shadows, blurry --v 6.0`

function triggerFileInput() {
  fileInputRef.value?.click()
}

function acceptFile(file: File) {
  if (!file.type.startsWith('image/')) {
    ElMessage.warning('请选择图片文件（PNG / JPG / WEBP / BMP）')
    return
  }
  if (file.size > 20 * 1024 * 1024) {
    ElMessage.warning('图片大小不能超过 20MB')
    return
  }
  if (sourcePreviewUrl.value) {
    URL.revokeObjectURL(sourcePreviewUrl.value)
  }
  pickedFile.value = file
  sourcePreviewUrl.value = URL.createObjectURL(file)
  const stem = file.name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ').trim()
  if (stem && (opts.name === 'Custom Character' || !opts.name.trim())) {
    opts.name = stem
  }
  runConvert()
}

function onFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  const f = input.files?.[0]
  if (f) acceptFile(f)
  input.value = ''
}

function onDropFile(e: DragEvent) {
  isDragging.value = false
  const f = e.dataTransfer?.files?.[0]
  if (f) acceptFile(f)
}

function onPaste(e: ClipboardEvent) {
  if (activeTab.value !== 'converter') return
  const items = e.clipboardData?.items
  if (!items) return
  for (const item of items) {
    if (item.type.startsWith('image/')) {
      const f = item.getAsFile()
      if (f) {
        acceptFile(f)
        ElMessage.success('已从剪贴板读取图片')
        break
      }
    }
  }
}

onMounted(() => {
  window.addEventListener('paste', onPaste)
})

onBeforeUnmount(() => {
  window.removeEventListener('paste', onPaste)
  if (sourcePreviewUrl.value) {
    URL.revokeObjectURL(sourcePreviewUrl.value)
  }
})

async function runConvert() {
  if (!pickedFile.value) {
    ElMessage.warning('请先上传角色图片')
    return
  }
  errorMsg.value = ''
  converting.value = true
  try {
    const res = await convertImageToSkin(pickedFile.value, {
      ...opts,
      name: opts.name.trim() || 'Custom Character',
      blood_color: opts.blood_color || '#d91f1f',
      part_scales: Object.keys(partScales).length ? { ...partScales } : undefined,
    })
    result.value = res
    ElMessage.success('皮肤转换成功！')
  } catch (err: any) {
    errorMsg.value = err?.response?.data?.error || err?.message || '转换失败，请检查图片格式后重试'
  } finally {
    converting.value = false
  }
}

function downloadMelmod() {
  if (!result.value) return
  const binStr = atob(result.value.melmodBase64)
  const bytes = new Uint8Array(binStr.length)
  for (let i = 0; i < binStr.length; i++) {
    bytes[i] = binStr.charCodeAt(i)
  }
  const blob = new Blob([bytes], { type: 'application/octet-stream' })
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = result.value.filename || 'custom_skin.melmod'
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

function downloadCurrentPreview() {
  if (!result.value) return
  const dataUrl = previewView.value === 'anatomy' ? result.value.anatomyPng : result.value.previewPng
  const suffix = previewView.value === 'anatomy' ? '_anatomy.png' : '_preview.png'
  const baseName = (result.value.filename || 'skin.melmod').replace(/\.melmod$/i, '')
  const a = document.createElement('a')
  a.href = dataUrl
  a.download = `${baseName}${suffix}`
  document.body.appendChild(a)
  a.click()
  a.remove()
}

async function copyText(text: string) {
  try {
    await navigator.clipboard.writeText(text)
    ElMessage.success('提示词已复制到剪贴板')
  } catch {
    ElMessage.error('复制失败，请手动选中复制')
  }
}

function formatBytes(bytes: number): string {
  if (!bytes || bytes <= 0) return '0 B'
  const k = 1024
  const units = ['B', 'KB', 'MB']
  const i = Math.min(units.length - 1, Math.floor(Math.log(bytes) / Math.log(k)))
  return `${(bytes / Math.pow(k, i)).toFixed(i === 0 ? 0 : 1)} ${units[i]}`
}
</script>

<style scoped>
.skin-page {
  max-width: 1320px;
  margin: 0 auto;
  padding: 20px 20px 48px;
}

.page-header {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
  flex-wrap: wrap;
  margin-bottom: 18px;
}

.page-header h2 {
  margin: 0 0 6px;
  font-size: 22px;
  font-weight: 700;
}

.desc {
  margin: 0;
  font-size: 13.5px;
  color: var(--el-text-color-secondary);
}

.panel-card {
  border-radius: 12px;
  margin-bottom: 16px;
}

.card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  font-weight: 600;
}

.card-head.wrap {
  flex-wrap: wrap;
}

.dropzone {
  border: 2px dashed var(--el-border-color);
  border-radius: 10px;
  padding: 20px 14px;
  text-align: center;
  cursor: pointer;
  background: var(--el-fill-color-lighter);
  transition: all 0.2s ease;
  margin-bottom: 16px;
}

.dropzone:hover,
.dropzone.dragover {
  border-color: var(--el-color-primary);
  background: var(--el-color-primary-light-9);
}

.dropzone.has-file {
  padding: 12px;
  display: flex;
  align-items: center;
  gap: 12px;
  text-align: left;
}

.upload-icon {
  font-size: 32px;
  color: var(--el-color-primary);
  margin-bottom: 6px;
}

.drop-title {
  font-size: 14px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.drop-sub {
  font-size: 12px;
  color: var(--el-text-color-secondary);
  margin-top: 4px;
}

.source-thumb {
  width: 72px;
  height: 54px;
  object-fit: contain;
  background: #fff;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 6px;
  flex-shrink: 0;
}

.file-meta {
  min-width: 0;
  flex: 1;
}

.file-name {
  display: block;
  font-size: 13px;
  font-weight: 600;
  color: var(--el-text-color-primary);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.file-size {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.blood-row {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.color-swatch {
  width: 24px;
  height: 24px;
  border-radius: 6px;
  border: 2px solid var(--el-border-color);
  cursor: pointer;
  transition: transform 0.12s ease, border-color 0.12s ease;
  padding: 0;
}

.color-swatch:hover {
  transform: scale(1.1);
}

.color-swatch.active {
  border-color: var(--el-color-primary);
  box-shadow: 0 0 0 2px var(--el-color-primary-light-7);
}

.toggles-grid {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 4px 12px;
  width: 100%;
}

.part-scale-collapse {
  margin-bottom: 14px;
  border-radius: 8px;
  overflow: hidden;
  border: 1px solid var(--el-border-color-lighter);
}

.part-scale-collapse :deep(.el-collapse-item__header) {
  padding: 0 12px;
  height: 40px;
  background: var(--el-fill-color-lighter);
  font-size: 13px;
  font-weight: 600;
}

.part-scale-collapse :deep(.el-collapse-item__wrap) {
  border-bottom: none;
}

.part-scale-collapse :deep(.el-collapse-item__content) {
  padding: 12px;
}

.part-collapse-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  width: 100%;
  padding-right: 6px;
}

.part-collapse-label {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.part-collapse-right {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-shrink: 0;
}

.expand-hint {
  font-size: 12px;
  font-weight: 500;
  color: var(--el-color-primary);
}

.part-select-row {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 10px;
}

.part-slider-item {
  margin-bottom: 4px;
}

.slider-head {
  display: flex;
  justify-content: space-between;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.slider-val {
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.modified-tags-wrap {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px dashed var(--el-border-color-lighter);
}

.modified-tags-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  margin-bottom: 6px;
}

.modified-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.modified-tags :deep(.el-tag) {
  cursor: pointer;
}

.action-buttons {
  display: flex;
  gap: 10px;
  margin-top: 8px;
}

.flex-1 {
  flex: 1;
}

.mt-12 {
  margin-top: 12px;
}

.mb-10 {
  margin-bottom: 10px;
}

.preview-controls {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.preview-stage {
  min-height: 520px;
  background: #1e212a;
  border-radius: 10px;
  display: flex;
  align-items: center;
  justify-content: center;
  padding: 16px;
  overflow: auto;
}

.empty-stage {
  text-align: center;
  color: #cbd5e1;
  max-width: 380px;
}

.empty-emoji {
  font-size: 46px;
  margin-bottom: 10px;
}

.empty-title {
  font-size: 15px;
  font-weight: 600;
  margin: 0 0 8px;
  color: #f8fafc;
}

.empty-sub {
  font-size: 12.5px;
  color: #94a3b8;
  margin: 0 0 16px;
  line-height: 1.6;
}

.img-stage {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
}

.preview-img {
  max-width: 100%;
  max-height: 560px;
  border-radius: 8px;
  image-rendering: pixelated;
  box-shadow: 0 8px 24px rgba(0, 0, 0, 0.35);
}

.anatomy-legend {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
  justify-content: center;
  font-size: 12px;
  color: #94a3b8;
}

.parts-grid {
  width: 100%;
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
  gap: 12px;
  align-self: flex-start;
}

.part-tile {
  background: #282d3a;
  border: 1px solid #383f52;
  border-radius: 8px;
  padding: 10px 8px;
  text-align: center;
}

.part-img-box {
  height: 82px;
  display: flex;
  align-items: center;
  justify-content: center;
  background-image:
    linear-gradient(45deg, #212530 25%, transparent 25%),
    linear-gradient(-45deg, #212530 25%, transparent 25%),
    linear-gradient(45deg, transparent 75%, #212530 75%),
    linear-gradient(-45deg, transparent 75%, #212530 75%);
  background-size: 12px 12px;
  background-position: 0 0, 0 6px, 6px -6px, -6px 0;
  border-radius: 6px;
  margin-bottom: 6px;
}

.part-img {
  max-width: 90%;
  max-height: 76px;
  object-fit: contain;
  image-rendering: pixelated;
}

.part-label {
  font-size: 12.5px;
  font-weight: 600;
  color: #f1f5f9;
}

.part-dim {
  font-size: 11px;
  color: #94a3b8;
  margin-top: 2px;
}

.status-bar {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--el-border-color-lighter);
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex-wrap: wrap;
}

.status-left,
.status-right {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.status-text,
.status-meta {
  font-size: 12.5px;
  color: var(--el-text-color-secondary);
}

.mini-icon {
  width: 37px;
  height: 32px;
  image-rendering: pixelated;
  border-radius: 4px;
}

/* Prompts & Template tab */
.template-actions {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.template-box {
  background: #fff;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 8px;
  text-align: center;
  margin-bottom: 12px;
}

.template-img {
  max-width: 100%;
  height: auto;
  display: block;
  margin: 0 auto;
  border-radius: 4px;
}

.template-tip {
  font-size: 12.5px;
  color: var(--el-text-color-secondary);
  line-height: 1.6;
  margin: 0;
}

.sub-heading {
  margin: 0 0 10px;
  font-size: 14px;
  font-weight: 600;
}

.prompt-code {
  background: var(--el-fill-color-light);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  padding: 12px 14px;
  font-size: 12.5px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  margin: 0;
  font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
  max-height: 260px;
  overflow-y: auto;
}

.usage-tips h4 {
  margin: 0 0 8px;
  font-size: 14px;
}

.usage-tips ol {
  margin: 0;
  padding-left: 18px;
  font-size: 13px;
  color: var(--el-text-color-regular);
  line-height: 1.75;
}

.usage-tips code {
  background: var(--el-fill-color-light);
  padding: 1px 5px;
  border-radius: 4px;
  font-size: 12px;
}
</style>
