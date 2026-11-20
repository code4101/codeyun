<template>
  <div class="ai-config-page">
    <section class="hero-panel">
      <div class="hero-copy">
        <h1>AI配置</h1>
      </div>
    </section>

    <div class="workspace-grid">
      <aside class="provider-panel">
        <section class="panel-card">
          <el-segmented
            v-model="assetMode"
            class="asset-mode-tabs"
            :options="assetModeOptions"
            @change="handleAssetModeChange"
          />
          <div v-if="assetMode === 'providers'" ref="providerListRef" class="provider-list">
            <button
              type="button"
              class="provider-item provider-overview-item"
              :class="{ active: providerOverviewActive }"
              @click="providerOverviewActive = true"
            >
              <div class="provider-item-main">
                <span class="provider-item-label">聚合查看</span>
                <span class="provider-item-model">共 {{ visibleResourceModelCount }} 个模型</span>
              </div>
            </button>
            <div
              v-for="provider in visibleProviders"
              :key="provider.id"
              class="provider-card"
            >
              <button
                type="button"
                class="provider-item"
                :class="{ active: !providerOverviewActive && selectedProviderId === provider.id }"
                @click="handleProviderAssetChange(provider.id)"
              >
                <div class="provider-item-main">
                  <span class="provider-item-label">{{ provider.label }}</span>
                  <span class="provider-item-model">
                    {{ getProviderSummaryModel(provider.id) }}
                  </span>
                </div>
                <div class="provider-item-meta">
                  <span
                    class="provider-item-state"
                    :class="getProviderStateClass(provider.id)"
                  >
                    {{ getProviderStateLabel(provider.id) }}
                  </span>
                </div>
              </button>
              <button
                v-if="isAuthenticated"
                type="button"
                class="hover-delete-button provider-delete-button"
                title="删除"
                aria-label="删除"
                @click.stop="deleteProviderCard(provider.id)"
              >
                <el-icon><Delete /></el-icon>
              </button>
            </div>
          </div>
          <div v-if="assetMode === 'providers' && isAuthenticated" class="provider-footer">
            <el-button
              class="asset-add-button"
              size="large"
              @click="openCustomProviderDialog"
            >
              新增
            </el-button>
            <el-button
              v-if="hiddenProviders.length"
              class="hidden-providers-button"
              text
              @click="hiddenProvidersDialogVisible = true"
            >
              已隐藏 {{ hiddenProviders.length }} 个
            </el-button>
          </div>
          <div v-if="assetMode === 'apps' && aiAppStore.appDefinitions.length" ref="appTreeRef" class="app-tree">
            <div
              v-for="(group, groupIndex) in appDefinitionTree"
              :key="group.key"
              class="app-tree-group"
            >
              <div class="app-tree-group-header">
                <SortableOrderHandle
                  :index="groupIndex"
                  :total="appDefinitionTree.length"
                  class="app-group-order-handle"
                  size="xs"
                  title="拖拽调整分组顺序"
                  aria-label="拖拽调整分组顺序"
                />
                <button
                  type="button"
                  class="app-tree-group-toggle"
                  @click="toggleAppGroup(group.key)"
                >
                  <span class="app-tree-caret" :class="{ expanded: isAppGroupExpanded(group.key) }">›</span>
                  <span class="app-tree-group-label">{{ group.label }}</span>
                  <span class="app-tree-count">{{ group.children.length }}</span>
                </button>
              </div>
              <div
                v-if="isAppGroupExpanded(group.key)"
                :ref="el => setAppListRef(group.key, el)"
                class="provider-list app-list"
              >
                <div
                  v-for="(appDefinition, appIndex) in group.children"
                  :key="appDefinition.id"
                  class="provider-item app-tree-item"
                  :class="{ active: selectedAppId === appDefinition.id }"
                >
                  <SortableOrderHandle
                    :index="appIndex"
                    :total="group.children.length"
                    class="app-item-order-handle"
                    size="xs"
                    title="拖拽调整业务顺序"
                    aria-label="拖拽调整业务顺序"
                  />
                  <button
                    type="button"
                    class="app-tree-item-button"
                    @click="handleAppAssetChange(appDefinition.id)"
                  >
                    <div class="provider-item-main">
                      <span class="provider-item-label">{{ appDefinition.label }}</span>
                      <span class="provider-item-model">
                        {{ getAppSummaryModel(appDefinition.id) }}
                      </span>
                    </div>
                  </button>
                </div>
              </div>
            </div>
          </div>
        </section>
      </aside>

      <section class="editor-panel">
        <section v-if="assetMode === 'providers' && providerOverviewActive" class="panel-card resource-panel">
          <table class="resource-table">
            <thead>
              <tr>
                <th class="resource-vendor-col">厂家</th>
                <th class="resource-model-col">模型</th>
                <th>渠道</th>
              </tr>
            </thead>
            <tbody>
              <!-- 厂家首行用稳定 key：隐藏首个模型时厂家格（及打开的勾选弹层）不重建 -->
              <tr v-for="row in resourceRows" :key="row.vendorRowSpan ? `vendor-head:${row.vendor}` : row.key">
                <td
                  v-if="row.vendorRowSpan"
                  :rowspan="row.vendorRowSpan"
                  class="resource-vendor-cell"
                  :class="{ 'is-menu-open': openVendorMenu === row.vendor }"
                >
                  <div class="resource-vendor-inner">
                    <span>{{ row.vendor }}</span>
                    <el-popover
                      v-if="isAuthenticated"
                      trigger="click"
                      placement="bottom-start"
                      width="auto"
                      popper-class="resource-model-filter-popper"
                      @show="openVendorMenu = row.vendor"
                      @hide="openVendorMenu === row.vendor && (openVendorMenu = '')"
                    >
                      <template #reference>
                        <button type="button" class="resource-vendor-gear" aria-label="选择显示的模型">
                          <el-icon><Setting /></el-icon>
                        </button>
                      </template>
                      <div class="resource-model-filter">
                        <el-checkbox
                          v-for="model in row.vendorModels"
                          :key="model.key"
                          :model-value="!hiddenModelKeySet.has(model.key)"
                          @change="value => setResourceModelVisible(model.key, Boolean(value))"
                        >
                          {{ model.label }}
                        </el-checkbox>
                      </div>
                    </el-popover>
                  </div>
                </td>
                <td>
                  <span v-if="!row.placeholder" class="resource-model-name" :title="row.label">{{ row.label }}</span>
                </td>
                <td>
                  <ResourceChannelChips
                    :channels="row.channels"
                    :sortable="isAuthenticated"
                    @select="handleProviderAssetChange"
                    @reorder="ids => reorderModelChannels(row.key, ids)"
                  />
                </td>
              </tr>
            </tbody>
          </table>
        </section>

        <section v-else-if="assetMode === 'providers'" class="panel-card">
          <div
            v-if="savingProviderConfig || currentProviderSharingLabel || currentProviderDisabled || canToggleCurrentProviderDisabled || (isAuthenticated && currentProvider?.is_custom && currentProviderCanManage)"
            class="panel-header editor-header"
          >
            <div class="panel-header-actions">
              <el-tag v-if="savingProviderConfig" type="info" effect="plain">
                保存中
              </el-tag>
              <el-tag v-if="currentProviderDisabled" type="danger" effect="plain">
                {{ currentProviderDisabledReason }}
              </el-tag>
              <el-button
                v-if="canToggleCurrentProviderDisabled"
                text
                :type="currentProviderDisabled ? 'warning' : 'info'"
                @click="toggleCurrentProviderDisabled"
              >
                {{ currentProviderDisabled ? '启用' : '停用' }}
              </el-button>
              <el-tag v-if="currentProviderSharingLabel" type="info" effect="plain">
                {{ currentProviderSharingLabel }}
              </el-tag>
              <el-button
                v-if="isAuthenticated && currentProvider?.is_custom && currentProviderCanManage"
                text
                type="danger"
                @click="deleteCurrentCustomProvider"
              >
                删除当前来源
              </el-button>
            </div>
          </div>

          <el-form label-position="top" class="settings-form">
            <el-form-item>
              <template #label>
                <div class="form-section-label">
                  <div class="form-section-label-main">
                    <span>{{ currentProviderConnectionFieldLabel }}</span>
                    <el-button
                      v-if="isAuthenticated && !currentProviderConnectionReadonly"
                      class="section-add-button"
                      text
                      :icon="Plus"
                      :disabled="savingProviderConfig"
                      :title="`新增${currentProviderConnectionFieldLabel}`"
                      @click="openAddCurrentProviderBaseUrlDialog"
                    />
                  </div>
                  <el-button
                    class="section-check-button"
                    text
                    :icon="RefreshRight"
                    :loading="statusLoading"
                    @click="refreshStatus()"
                  >
                    检查连接
                  </el-button>
                </div>
              </template>
              <div
                v-if="isAuthenticated && !currentProviderConnectionReadonly"
                class="base-url-editor"
              >
                <div v-if="currentProviderSavedBaseUrls.length" class="saved-key-section saved-base-url-section">
                  <div class="saved-key-list">
                    <div
                      v-for="savedBaseUrl in currentProviderSavedBaseUrls"
                      :key="savedBaseUrl.id"
                      class="saved-key-item saved-choice-item"
                      :class="{ active: savedBaseUrl.is_active }"
                      role="radio"
                      :aria-checked="savedBaseUrl.is_active"
                      tabindex="0"
                      @click="!savedBaseUrl.is_active && activateCurrentProviderBaseUrl(savedBaseUrl.id)"
                      @keydown.enter.prevent="!savedBaseUrl.is_active && activateCurrentProviderBaseUrl(savedBaseUrl.id)"
                      @keydown.space.prevent="!savedBaseUrl.is_active && activateCurrentProviderBaseUrl(savedBaseUrl.id)"
                    >
                      <input
                        class="saved-choice-radio"
                        type="radio"
                        :name="`provider-base-url-${selectedProviderId}`"
                        :checked="savedBaseUrl.is_active"
                        :disabled="activatingProviderBaseUrlId === savedBaseUrl.id || deletingProviderBaseUrlId === savedBaseUrl.id || savingProviderBaseUrlId === savedBaseUrl.id"
                        @click.stop
                        @change="activateCurrentProviderBaseUrl(savedBaseUrl.id)"
                      >
                      <div class="saved-key-meta saved-base-url-meta">
                        <el-input
                          v-if="isEditingCurrentProviderBaseUrl(savedBaseUrl.id)"
                          v-model="providerBaseUrlEditDraft"
                          class="saved-inline-edit"
                          autofocus
                          clearable
                          :disabled="savingProviderBaseUrlId === savedBaseUrl.id"
                          @click.stop
                          @dblclick.stop
                          @keyup.enter="finishEditCurrentProviderBaseUrl(savedBaseUrl.id)"
                          @keyup.esc="cancelEditCurrentProviderBaseUrl(savedBaseUrl.id)"
                          @blur="finishEditCurrentProviderBaseUrl(savedBaseUrl.id)"
                        />
                        <span
                          v-else
                          class="saved-base-url-value editable-list-value"
                          @dblclick.stop="startEditCurrentProviderBaseUrl(savedBaseUrl)"
                        >
                          {{ savedBaseUrl.value }}
                        </span>
                      </div>
                      <div class="saved-key-actions">
                        <el-button
                          class="row-remove-button"
                          text
                          size="small"
                          type="danger"
                          :icon="Minus"
                          :disabled="savingProviderBaseUrlId === savedBaseUrl.id"
                          :loading="deletingProviderBaseUrlId === savedBaseUrl.id"
                          title="删除地址"
                          aria-label="删除地址"
                          @click.stop="deleteCurrentProviderBaseUrl(savedBaseUrl.id)"
                        />
                      </div>
                    </div>
                  </div>
                </div>
              </div>
              <el-input
                v-else
                v-model="currentBaseUrl"
                clearable
                :disabled="currentProviderConnectionReadonly"
                :placeholder="currentProviderConnectionPlaceholder"
                @change="handleProviderBaseUrlChange"
              />
            </el-form-item>
            <div
              v-if="isAuthenticated && currentProviderHasSavedConfig && !currentProviderRequiresApiKey && !currentProviderUsesSystemAccessKeys"
              class="account-config-row"
            >
              <el-button
                text
                size="small"
                :loading="removingProviderConfig"
                @click="removeCurrentProviderConfig"
              >
                清除账号保存
              </el-button>
            </div>

            <el-form-item v-if="currentProviderHasKeySection">
              <template #label>
                <div class="form-section-label">
                  <div class="form-section-label-main">
                    <span>{{ currentProviderKeyFieldLabel }}</span>
                    <el-popover
                      v-if="currentProviderKeyHelpVisible"
                      trigger="click"
                      placement="right-start"
                      :width="360"
                      popper-class="ai-config-key-help-popover"
                    >
                      <template #reference>
                        <el-button
                          class="section-help-button"
                          text
                          :icon="QuestionFilled"
                          title="访问 Key 说明"
                          aria-label="访问 Key 说明"
                        />
                      </template>
                      <div class="key-help-content">
                        <div class="key-help-title">{{ currentProviderKeyHelpTitle }}</div>
                        <p>{{ currentProviderNativeKeyHelpText }}</p>
                        <p>{{ currentProviderAccessPolicyHelpText }}</p>
                      </div>
                    </el-popover>
                    <el-button
                      class="section-add-button"
                      text
                      :icon="Plus"
                      :disabled="savingProviderConfig || generatingOllamaAccessKey || generatingCodexAccessKey"
                      :title="`新增${currentProviderKeyFieldLabel}`"
                      @click="handleAddCurrentProviderKey"
                    />
                  </div>
                </div>
              </template>
              <div
                v-if="!currentProviderUsesSystemAccessKeys && isAuthenticated && currentProviderHasSavedConfig && !currentProviderSavedKeys.length"
                class="account-config-row"
              >
                <el-button
                  text
                  size="small"
                  :loading="removingProviderConfig"
                  @click="removeCurrentProviderConfig"
                >
                  清除账号保存
                </el-button>
              </div>
              <div v-if="currentProviderUsesSystemAccessKeys" class="saved-key-section">
                <div v-if="currentProviderSystemAccessKeys.length" class="saved-key-list">
                  <div
                    v-for="accessKey in currentProviderSystemAccessKeys"
                    :key="accessKey.id"
                    class="saved-key-item saved-choice-item"
                    :class="{ active: isCurrentSystemAccessKeyActive(accessKey) }"
                    role="radio"
                    :aria-checked="isCurrentSystemAccessKeyActive(accessKey)"
                    tabindex="0"
                    @click="!isCurrentSystemAccessKeyActive(accessKey) && activateCurrentSystemAccessKeyForCurrentProvider(accessKey)"
                    @keydown.enter.prevent="!isCurrentSystemAccessKeyActive(accessKey) && activateCurrentSystemAccessKeyForCurrentProvider(accessKey)"
                    @keydown.space.prevent="!isCurrentSystemAccessKeyActive(accessKey) && activateCurrentSystemAccessKeyForCurrentProvider(accessKey)"
                  >
                    <input
                      class="saved-choice-radio"
                      type="radio"
                      :name="`provider-key-${selectedProviderId}`"
                      :checked="isCurrentSystemAccessKeyActive(accessKey)"
                      :disabled="activatingProviderKeyId === accessKey.id || isCurrentSystemAccessKeyDeleting(accessKey.id)"
                      @click.stop
                      @change="activateCurrentSystemAccessKeyForCurrentProvider(accessKey)"
                      >
                    <div class="saved-key-meta">
                      <span class="saved-key-mask">
                        {{ getCurrentSystemAccessKeyDisplayValue(accessKey.id, accessKey.masked_value) }}
                      </span>
                      <el-button
                        class="saved-key-eye-button"
                        text
                        size="small"
                        :icon="isCurrentSystemAccessKeyPlaintextVisible(accessKey.id) ? View : Hide"
                        :loading="isCurrentSystemAccessKeyRevealing(accessKey.id)"
                        :title="isCurrentSystemAccessKeyPlaintextVisible(accessKey.id) ? '隐藏明文' : '查看明文'"
                        @click.stop="toggleCurrentSystemAccessKeyPlaintext(accessKey.id)"
                      />
                    </div>
                    <div class="saved-key-actions">
                      <el-button
                        class="row-remove-button"
                        text
                        size="small"
                        type="danger"
                        :icon="Minus"
                        :loading="isCurrentSystemAccessKeyDeleting(accessKey.id)"
                        :title="`删除${currentProviderKeyFieldLabel}`"
                        :aria-label="`删除${currentProviderKeyFieldLabel}`"
                        @click.stop="deleteCurrentSystemAccessKey(accessKey)"
                      />
                    </div>
                  </div>
                </div>
                <div v-else-if="currentProviderSystemAccessKeysLoading" class="model-list-empty">
                  加载中
                </div>
              </div>
              <div v-else-if="isAuthenticated && currentProviderSavedKeys.length" class="saved-key-section">
                <div class="saved-key-list">
                  <div
                    v-for="savedKey in currentProviderSavedKeys"
                    :key="savedKey.id"
                    class="saved-key-item saved-choice-item"
                    :class="{ active: savedKey.is_active }"
                    role="radio"
                    :aria-checked="savedKey.is_active"
                    tabindex="0"
                    @click="!savedKey.is_active && activateCurrentProviderKey(savedKey.id)"
                    @keydown.enter.prevent="!savedKey.is_active && activateCurrentProviderKey(savedKey.id)"
                    @keydown.space.prevent="!savedKey.is_active && activateCurrentProviderKey(savedKey.id)"
                  >
                    <input
                      class="saved-choice-radio"
                      type="radio"
                      :name="`provider-key-${selectedProviderId}`"
                      :checked="savedKey.is_active"
                      :disabled="activatingProviderKeyId === savedKey.id || deletingProviderKeyId === savedKey.id || savingProviderKeyId === savedKey.id"
                      @click.stop
                      @change="activateCurrentProviderKey(savedKey.id)"
                      >
                    <div class="saved-key-meta">
                      <el-input
                        v-if="isEditingCurrentProviderKey(savedKey.id)"
                        v-model="providerKeyEditDraft"
                        class="saved-inline-edit saved-key-edit-input"
                        type="password"
                        show-password
                        autofocus
                        clearable
                        :disabled="savingProviderKeyId === savedKey.id"
                        @click.stop
                        @dblclick.stop
                        @keyup.enter="finishEditCurrentProviderKey(savedKey.id)"
                        @keyup.esc="cancelEditCurrentProviderKey(savedKey.id)"
                        @blur="finishEditCurrentProviderKey(savedKey.id)"
                      />
                      <template v-else>
                        <span v-if="currentProviderHasKeyModels && savedKey.label" class="saved-key-label">{{ savedKey.label }}</span>
                        <span
                          class="saved-key-mask editable-list-value"
                          @dblclick.stop="startEditCurrentProviderKey(savedKey)"
                        >
                          {{ getCurrentProviderKeyDisplayValue(savedKey.id, savedKey.masked_value) }}
                        </span>
                        <el-button
                          class="saved-key-eye-button"
                          text
                          size="small"
                          :icon="isCurrentProviderKeyPlaintextVisible(savedKey.id) ? View : Hide"
                          :loading="revealingProviderKeyId === savedKey.id"
                          :title="isCurrentProviderKeyPlaintextVisible(savedKey.id) ? '隐藏明文' : '查看明文'"
                          @click.stop="toggleCurrentProviderKeyPlaintext(savedKey.id)"
                        />
                      </template>
                      <div
                        v-if="currentProviderHasKeyModels || currentProviderSavedKeys.length > 1"
                        class="saved-key-models"
                        @click.stop
                        @dblclick.stop
                      >
                        <span
                          v-for="(modelName, modelIndex) in savedKey.models || []"
                          :key="`${savedKey.id}-${modelIndex}-${modelName}`"
                          class="saved-key-model-chip"
                        >
                          <span
                            class="editable-list-value"
                            title="双击修改"
                            @dblclick.stop="editCurrentProviderKeyModel(savedKey, modelIndex)"
                          >{{ modelName }}</span>
                          <button
                            type="button"
                            class="saved-key-model-remove"
                            title="删除模型"
                            aria-label="删除模型"
                            :disabled="savingProviderKeyId === savedKey.id"
                            @click.stop="removeCurrentProviderKeyModel(savedKey, modelIndex)"
                          >×</button>
                        </span>
                        <span v-if="!savedKey.models?.length" class="saved-key-models-empty">全部模型</span>
                        <el-button
                          class="saved-key-model-add"
                          text
                          size="small"
                          :icon="Plus"
                          :loading="savingProviderKeyId === savedKey.id"
                          title="为该 Key 新增模型"
                          aria-label="为该 Key 新增模型"
                          @click.stop="addCurrentProviderKeyModel(savedKey)"
                        />
                      </div>
                    </div>
                    <div class="saved-key-actions">
                      <el-button
                        class="row-remove-button"
                        text
                        size="small"
                        type="danger"
                        :icon="Minus"
                        :disabled="savingProviderKeyId === savedKey.id"
                        :loading="deletingProviderKeyId === savedKey.id"
                        title="删除 API Key"
                        aria-label="删除 API Key"
                        @click.stop="deleteCurrentProviderKey(savedKey.id)"
                      />
                    </div>
                  </div>
                </div>
              </div>
              <div v-if="!isAuthenticated" class="api-key-input-row">
                <el-input
                  v-model="currentApiKeyInput"
                  class="api-key-secret-input"
                  type="password"
                  show-password
                  clearable
                  :placeholder="currentProviderKeyInputPlaceholder"
                />
                <el-button
                  class="api-key-save-button"
                  type="primary"
                  :disabled="!currentApiKeyInput.trim()"
                  :loading="savingProviderConfig"
                  @click="saveCurrentProviderApiKey"
                >
                  保存
                </el-button>
              </div>
            </el-form-item>

            <el-form-item>
              <template #label>
                <div class="form-section-label">
                  <div class="form-section-label-main">
                    <span>预设模型</span>
                    <el-button
                      class="section-add-button"
                      text
                      :icon="Plus"
                      :disabled="savingProviderConfig"
                      title="新增模型"
                      @click="openAddPreferredModelDialog"
                    />
                  </div>
                </div>
              </template>
              <div class="model-list-editor">
                <div v-if="currentPreferredModels.length" ref="modelListRef" class="model-list">
                  <div
                    v-for="(modelName, index) in currentPreferredModels"
                    :key="`${selectedProviderId}-${index}-${modelName}`"
                    class="model-list-row"
                  >
                    <SortableOrderHandle
                      v-if="!currentProviderHasKeyModels"
                      :index="index"
                      :total="currentPreferredModels.length"
                      size="xs"
                    />
                    <el-input
                      v-if="isEditingPreferredModel(index)"
                      v-model="preferredModelEditDraft"
                      class="model-inline-edit"
                      autofocus
                      clearable
                      placeholder="输入模型名"
                      :disabled="savingPreferredModelIndex === index"
                      @click.stop
                      @dblclick.stop
                      @keyup.enter="finishEditPreferredModel(index)"
                      @keyup.esc="cancelEditPreferredModel(index)"
                      @blur="finishEditPreferredModel(index)"
                    />
                    <span
                      v-else
                      class="model-name-text editable-list-value"
                      @dblclick.stop="startEditPreferredModel(index, modelName)"
                    >
                      {{ modelName }}
                    </span>
                    <div class="model-list-actions">
                      <el-button
                        class="row-remove-button"
                        text
                        size="small"
                        type="danger"
                        :icon="Minus"
                        title="删除模型"
                        aria-label="删除模型"
                        @click="removePreferredModel(index)"
                      />
                    </div>
                  </div>
                </div>
                <div v-else class="model-list-empty">
                  暂无预设模型
                </div>
                <div v-if="currentProviderHasKeyModels" class="model-list-empty">
                  由各 Key 的模型清单合并而成；调用时自动选用包含该模型的 Key
                </div>
              </div>
            </el-form-item>
          </el-form>

          <DsPrivacyPanel v-if="selectedProviderId === 'ds' && userStore.isAdmin" />

          <el-alert
            v-if="status.error"
            :title="status.error"
            type="warning"
            :closable="false"
            class="status-alert"
          />
        </section>

        <section v-else class="panel-card">
          <div class="panel-header">
            <div>
              <p class="panel-kicker">应用设置</p>
              <h2>{{ currentAppDefinition?.label || '应用配置' }}</h2>
            </div>
            <div class="panel-header-actions">
              <el-tag :type="getCurrentAppStatusType()" effect="light">
                {{ getCurrentAppStatusLabel() }}
              </el-tag>
              <el-tag type="info" effect="plain">
                本地设置
              </el-tag>
            </div>
          </div>

          <el-form label-position="top" class="settings-form">
            <el-form-item label="AI来源">
              <el-select
                v-model="currentAppProviderId"
                filterable
                placeholder="选择一个已配置来源"
                class="app-provider-select"
              >
                <el-option
                  v-for="provider in providers"
                  :key="provider.id"
                  :label="provider.label"
                  :value="provider.id"
                />
              </el-select>
            </el-form-item>

            <el-form-item label="模型">
              <div class="app-model-row">
                <el-select
                  v-model="currentAppModel"
                  filterable
                  allow-create
                  default-first-option
                  clearable
                  placeholder="留空则跟随来源首选模型"
                  class="app-model-select"
                >
                  <el-option
                    v-for="modelName in currentAppModelOptions"
                    :key="`${resolvedCurrentAppProviderId}-${modelName}`"
                    :label="modelName"
                    :value="modelName"
                  />
                </el-select>
                <el-button text @click="clearCurrentAppModel">
                  跟随首选
                </el-button>
              </div>
            </el-form-item>
            <template v-if="selectedAppId === 'codex-diary'">
              <el-form-item v-for="task in diaryTasks" :key="task.id" :label="task.label">
                <el-select :model-value="currentAppConfig.task_models?.[task.id] || ''"
                  filterable allow-create default-first-option clearable placeholder="跟随上方默认模型"
                  @update:model-value="value => setDiaryTaskModel(task.id, value)">
                  <el-option v-for="name in currentAppModelOptions" :key="name" :label="name" :value="name" />
                </el-select>
              </el-form-item>
            </template>
          </el-form>

          <el-alert
            v-if="currentAppDescription"
            :title="currentAppDescription"
            type="info"
            :closable="false"
            class="status-alert"
          />
          <el-alert
            v-if="!currentAppIsReady"
            title="请先为这个应用绑定一个已可用的来源和模型。"
            type="warning"
            :closable="false"
            class="status-alert"
          />
        </section>
      </section>
    </div>

    <el-dialog
      v-model="hiddenProvidersDialogVisible"
      title="已隐藏的来源"
      width="420px"
    >
      <div class="hidden-provider-list">
        <div v-for="provider in hiddenProviders" :key="provider.id" class="hidden-provider-row">
          <span>{{ provider.label }}</span>
          <el-button size="small" @click="restoreHiddenProvider(provider.id)">恢复</el-button>
        </div>
      </div>
    </el-dialog>

    <el-dialog
      v-model="customProviderDialogVisible"
      title="新增来源"
      width="460px"
    >
      <el-form label-position="top">
        <el-form-item label="类型">
          <el-segmented
            v-model="customProviderDraft.kind"
            :options="customProviderKindOptions"
          />
        </el-form-item>
        <el-form-item label="名称">
          <el-input v-model="customProviderDraft.label" :placeholder="customProviderNamePlaceholder" />
        </el-form-item>
        <el-form-item :label="customProviderConnectionLabel">
          <el-input v-model="customProviderDraft.baseUrl" :placeholder="customProviderConnectionPlaceholder" />
        </el-form-item>
        <el-form-item label="默认模型">
          <el-input v-model="customProviderDraft.defaultModel" :placeholder="customProviderDefaultModelPlaceholder" />
        </el-form-item>
        <el-form-item label="权限">
          <el-segmented
            v-model="customProviderDraft.visibility"
            :options="customProviderVisibilityOptions"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="customProviderDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="creatingCustomProvider" @click="createCustomProvider">
          创建
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import DsPrivacyPanel from './DsPrivacyPanel.vue'
import { RESOURCE_MODEL_ALIASES } from '@lingnet/modelAliases'
import { computed, nextTick, onBeforeUnmount, onMounted, onUpdated, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { Delete, Hide, Minus, Plus, QuestionFilled, RefreshRight, Setting, View } from '@element-plus/icons-vue'
import Sortable from 'sortablejs'

import {
  createAiChatCodexAccessKey,
  createAiChatOllamaAccessKey,
  deleteAiChatCodexAccessKey,
  deleteAiChatOllamaAccessKey,
  fetchAiChatCodexAccessKeys,
  fetchAiChatOllamaAccessKeys,
  fetchAiChatHiddenModels,
  fetchAiChatHiddenProviders,
  fetchAiChatProviderOrder,
  fetchAiChatModelChannelOrder,
  saveAiChatModelChannelOrder,
  saveAiChatProviderOrder,
  saveAiChatHiddenModels,
  fetchAiChatStatus,
  hideAiChatProvider,
  revealAiChatCodexAccessKey,
  revealAiChatOllamaAccessKey,
  revealAiChatProviderKey,
  showAiChatProvider,
  type AiChatCodexAccessKeySummary,
  type AiChatOllamaAccessKeySummary,
  type AiChatSavedApiKeySummary,
  type AiChatSavedBaseUrlSummary,
  type AiChatStatusResponse,
} from '@/api/aiChat'
import SortableOrderHandle from '@/components/SortableOrderHandle.vue'
import ResourceChannelChips from './ResourceChannelChips.vue'
import { useAiAppStore, type AiAppDefinition } from '@/store/aiAppStore'
import { useAiProviderStore } from '@/store/aiProviderStore'
import { useUserStore } from '@/store/userStore'
import { useSortableList } from '@/utils/useSortableList'

interface CustomProviderDraft {
  label: string
  kind: 'openai_compatible' | 'codex_cli'
  visibility: 'private' | 'public'
  baseUrl: string
  defaultModel: string
}

type AiChatSystemAccessKeySummary = AiChatOllamaAccessKeySummary | AiChatCodexAccessKeySummary
type AssetMode = 'providers' | 'apps'
const ASSET_MODE_STORAGE_KEY = 'codeyun_ai_config_asset_mode'
const APP_TREE_ORDER_STORAGE_KEY = 'codeyun_ai_config_app_tree_order'

interface AppDefinitionGroup {
  key: string
  label: string
  children: AiAppDefinition[]
}

interface AppTreeOrderPayload {
  version: 1
  groups: string[]
  items: Record<string, string[]>
}

const FALLBACK_APP_GROUPS: Record<string, string> = {
  'note-taxonomy': '星图笔记',
  'codex-diary': '星图笔记',
  'codex-daily-summary': '开发工具',
  'note-sheet-clockin-link-detection': '考勤',
  'note-sheet-excel-import': '考勤',
  'ai-git-commit': '开发工具',
  'rime-lint': '文本工具',
  'fanxiu-pseudocode': '凡修',
  'attendance-precheck': '考勤',
}

const APP_GROUP_ORDER = ['星图笔记', '考勤', '开发工具', '文本工具', '凡修', '其他']

function resolveAppGroup(definition: AiAppDefinition) {
  return definition.group?.trim() || FALLBACK_APP_GROUPS[definition.id] || '其他'
}

function loadAssetMode(): AssetMode {
  if (typeof window === 'undefined') {
    return 'providers'
  }
  const storedValue = window.localStorage.getItem(ASSET_MODE_STORAGE_KEY)
  return storedValue === 'apps' || storedValue === 'providers' ? storedValue : 'providers'
}

function saveAssetMode(value: AssetMode) {
  if (typeof window === 'undefined') {
    return
  }
  window.localStorage.setItem(ASSET_MODE_STORAGE_KEY, value)
}

function loadAppTreeOrder(): AppTreeOrderPayload {
  if (typeof window === 'undefined') {
    return { version: 1, groups: [], items: {} }
  }
  try {
    const payload = JSON.parse(window.localStorage.getItem(APP_TREE_ORDER_STORAGE_KEY) || '{}') as Partial<AppTreeOrderPayload>
    const groups = Array.isArray(payload.groups)
      ? payload.groups.filter((item): item is string => typeof item === 'string' && !!item.trim())
      : []
    const rawItems = payload.items && typeof payload.items === 'object' ? payload.items : {}
    const items = Object.fromEntries(
      Object.entries(rawItems).map(([groupKey, ids]) => [
        groupKey,
        Array.isArray(ids)
          ? ids.filter((item): item is string => typeof item === 'string' && !!item.trim())
          : [],
      ]),
    )
    return { version: 1, groups, items }
  } catch {
    return { version: 1, groups: [], items: {} }
  }
}

function saveAppTreeOrder(groups: string[], items: Record<string, string[]>) {
  if (typeof window === 'undefined') {
    return
  }
  const payload: AppTreeOrderPayload = { version: 1, groups, items }
  window.localStorage.setItem(APP_TREE_ORDER_STORAGE_KEY, JSON.stringify(payload))
}

function moveItem<T>(items: T[], oldIndex: number, newIndex: number) {
  const nextItems = [...items]
  const [moved] = nextItems.splice(oldIndex, 1)
  if (moved !== undefined) {
    nextItems.splice(newIndex, 0, moved)
  }
  return nextItems
}

const aiProviderStore = useAiProviderStore()
const aiAppStore = useAiAppStore()
const userStore = useUserStore()

const assetMode = ref<AssetMode>(loadAssetMode())
const selectedProviderId = ref('')
const selectedAppId = ref('note-taxonomy')
const expandedAppGroups = ref<Set<string>>(new Set())
const appTreeOrderPayload = loadAppTreeOrder()
const appGroupOrder = ref<string[]>(appTreeOrderPayload.groups)
const appItemOrders = ref<Record<string, string[]>>(appTreeOrderPayload.items)
const appTreeRef = ref<HTMLElement | null>(null)
const appListRefs = new Map<string, HTMLElement>()
let appTreeSortable: Sortable | null = null
let appListSortables = new Map<string, Sortable>()
const assetModeOptions = [
  { label: '模型', value: 'providers' },
  { label: '业务', value: 'apps' },
]
const providerOverviewActive = ref(true)
const hiddenProviderIds = ref<string[]>([])
const providerOrderIds = ref<string[]>([])
const modelChannelOrder = ref<Record<string, string[]>>({})
const providerListRef = ref<HTMLElement | null>(null)
const hiddenModelKeys = ref<string[]>([])
const hiddenModelKeySet = computed(() => new Set(hiddenModelKeys.value))
const openVendorMenu = ref('')
let hiddenModelsSaveSeq = 0
const hiddenProvidersDialogVisible = ref(false)
const status = reactive<AiChatStatusResponse>({
  provider: 'ollama',
  label: 'Ollama',
  kind: 'ollama',
  is_custom: false,
  sharing_mode: 'builtin',
  can_manage: false,
  available: false,
  requires_auth: false,
  configured: true,
  supports_stream: true,
  supports_vision: true,
  requires_api_key: true,
  base_url: '',
  default_model: 'qwen3.5:4b',
  models: [],
  error: '',
})
const statusLoading = ref(false)
const savingProviderConfig = ref(false)
const removingProviderConfig = ref(false)
const activatingProviderBaseUrlId = ref('')
const deletingProviderBaseUrlId = ref('')
const editingProviderBaseUrlId = ref('')
const savingProviderBaseUrlId = ref('')
const providerBaseUrlEditDraft = ref('')
const providerBaseUrlEditOriginal = ref('')
const activatingProviderKeyId = ref('')
const revealingProviderKeyId = ref('')
const deletingProviderKeyId = ref('')
const editingProviderKeyId = ref('')
const savingProviderKeyId = ref('')
const providerKeyEditDraft = ref('')
const providerKeyEditOriginal = ref('')
const providerApiKeyPlaintexts = reactive<Record<string, string>>({})
const providerApiKeyPlaintextVisible = reactive<Record<string, boolean>>({})
const codexAccessKeys = ref<AiChatCodexAccessKeySummary[]>([])
const codexAccessKeyPlaintexts = reactive<Record<string, string>>({})
const codexAccessKeyPlaintextVisible = reactive<Record<string, boolean>>({})
const codexAccessKeysLoading = ref(false)
const generatingCodexAccessKey = ref(false)
const revealingCodexAccessKeyId = ref('')
const deletingCodexAccessKeyId = ref('')
const ollamaAccessKeys = ref<AiChatOllamaAccessKeySummary[]>([])
const ollamaAccessKeyPlaintexts = reactive<Record<string, string>>({})
const ollamaAccessKeyPlaintextVisible = reactive<Record<string, boolean>>({})
const ollamaAccessKeysLoading = ref(false)
const generatingOllamaAccessKey = ref(false)
const revealingOllamaAccessKeyId = ref('')
const deletingOllamaAccessKeyId = ref('')
const customProviderDialogVisible = ref(false)
const creatingCustomProvider = ref(false)
const baseUrlDrafts = reactive<Record<string, string>>({})
const apiKeyDrafts = reactive<Record<string, string>>({})
const newModelDrafts = reactive<Record<string, string>>({})
const modelListRef = ref<HTMLElement | null>(null)
const editingPreferredModelIndex = ref<number | null>(null)
const savingPreferredModelIndex = ref<number | null>(null)
const preferredModelEditDraft = ref('')
const preferredModelEditOriginal = ref('')

const customProviderDraft = reactive<CustomProviderDraft>({
  label: '',
  kind: 'openai_compatible',
  visibility: 'private',
  baseUrl: '',
  defaultModel: '',
})

const DEFAULT_CODEX_COMMAND = 'codex'
const DEFAULT_CODEX_MODEL = ''

const isAuthenticated = computed(() => userStore.isAuthenticated)
const isAdmin = computed(() => userStore.isAdmin)
const providers = computed(() => aiProviderStore.providers)
const visibleProviders = computed(() => {
  const hiddenIds = new Set(hiddenProviderIds.value)
  const rank = new Map(providerOrderIds.value.map((id, index) => [id, index]))
  // 卡片顺序即渠道优先级：已排序的按用户顺序，未排过的保持默认顺序排在后面
  return providers.value
    .filter(provider => !hiddenIds.has(provider.id))
    .map((provider, index) => ({ provider, index }))
    .sort((a, b) => (rank.get(a.provider.id) ?? Infinity) - (rank.get(b.provider.id) ?? Infinity) || a.index - b.index)
    .map(item => item.provider)
})
const hiddenProviders = computed(() => {
  const hiddenIds = new Set(hiddenProviderIds.value)
  return providers.value.filter(provider => hiddenIds.has(provider.id))
})
const currentProvider = computed(() => aiProviderStore.getProviderById(selectedProviderId.value))
const currentProviderConfig = computed(() => aiProviderStore.getProviderConfig(selectedProviderId.value))
const currentProviderCanManage = computed(() => currentProvider.value?.can_manage ?? false)
const appDefinitionTree = computed<AppDefinitionGroup[]>(() => {
  const groupMap = new Map<string, AppDefinitionGroup>()
  for (const definition of aiAppStore.appDefinitions) {
    const groupLabel = resolveAppGroup(definition)
    const key = groupLabel
    if (!groupMap.has(key)) {
      groupMap.set(key, {
        key,
        label: groupLabel,
        children: [],
      })
    }
    groupMap.get(key)?.children.push(definition)
  }
  return Array.from(groupMap.values()).map(group => {
    const itemOrder = appItemOrders.value[group.key] || []
    if (!itemOrder.length) {
      return group
    }
    const itemRanks = new Map(itemOrder.map((id, index) => [id, index]))
    return {
      ...group,
      children: [...group.children].sort((a, b) => {
        const rankA = itemRanks.get(a.id) ?? Number.MAX_SAFE_INTEGER
        const rankB = itemRanks.get(b.id) ?? Number.MAX_SAFE_INTEGER
        return rankA - rankB
      }),
    }
  }).sort((a, b) => {
    const savedOrderA = appGroupOrder.value.indexOf(a.key)
    const savedOrderB = appGroupOrder.value.indexOf(b.key)
    if (savedOrderA >= 0 || savedOrderB >= 0) {
      const rankA = savedOrderA >= 0 ? savedOrderA : Number.MAX_SAFE_INTEGER
      const rankB = savedOrderB >= 0 ? savedOrderB : Number.MAX_SAFE_INTEGER
      return rankA - rankB || a.label.localeCompare(b.label)
    }
    const orderA = APP_GROUP_ORDER.indexOf(a.label)
    const orderB = APP_GROUP_ORDER.indexOf(b.label)
    const rankA = orderA === -1 ? APP_GROUP_ORDER.length : orderA
    const rankB = orderB === -1 ? APP_GROUP_ORDER.length : orderB
    return rankA - rankB || a.label.localeCompare(b.label)
  })
})
const currentProviderSharingMode = computed(() => currentProvider.value?.sharing_mode || 'builtin')
const currentProviderRequiresApiKey = computed(() => currentProvider.value?.requires_api_key ?? status.requires_api_key)
const currentProviderHasSavedConfig = computed(() => currentProviderConfig.value.hasAccountConfig)
const currentProviderSavedBaseUrls = computed(() => currentProviderConfig.value.savedBaseUrls)
const currentProviderSavedKeys = computed(() => currentProviderConfig.value.savedKeys)
const currentProviderHasKeyModels = computed(() => currentProviderSavedKeys.value.some(savedKey => savedKey.models?.length))
const currentProviderIsOllama = computed(() => (selectedProviderId.value || '').trim().toLowerCase() === 'ollama')
const currentProviderUsesSystemOllamaKeys = computed(() => currentProviderIsOllama.value && isAdmin.value)
const currentProviderIsCodex = computed(() => (currentProvider.value?.kind || '').trim().toLowerCase() === 'codex_cli')
const currentProviderUsesSystemCodexKeys = computed(() => currentProviderIsCodex.value && isAdmin.value && currentProviderCanManage.value)
const currentProviderUsesSystemAccessKeys = computed(() => currentProviderUsesSystemOllamaKeys.value || currentProviderUsesSystemCodexKeys.value)
const currentProviderSystemAccessKeys = computed<AiChatSystemAccessKeySummary[]>(() => {
  if (currentProviderUsesSystemCodexKeys.value) {
    return codexAccessKeys.value
  }
  if (currentProviderUsesSystemOllamaKeys.value) {
    return ollamaAccessKeys.value
  }
  return []
})
const currentProviderSystemAccessKeysLoading = computed(() => (
  currentProviderUsesSystemCodexKeys.value
    ? codexAccessKeysLoading.value
    : ollamaAccessKeysLoading.value
))
const currentProviderHasKeySection = computed(() => currentProviderRequiresApiKey.value || currentProviderUsesSystemAccessKeys.value)
const currentProviderConnectionReadonly = computed(() => currentProviderIsCodex.value && !currentProviderCanManage.value)
const currentProviderConnectionFieldLabel = computed(() => currentProviderIsCodex.value ? '命令' : '地址')
const currentProviderConnectionPlaceholder = computed(() => {
  if (currentProviderIsCodex.value) {
    return '例如 codex 或 codex -p myprofile'
  }
  return '例如 http://127.0.0.1:11434 或 https://api.deepseek.com/v1'
})
const currentProviderKeyFieldLabel = computed(() => {
  if (currentProviderIsCodex.value) {
    return '访问 Token'
  }
  return currentProviderIsOllama.value ? '访问 Key' : 'API Key'
})
const currentProviderKeyInputPlaceholder = computed(() => {
  if (currentProviderIsOllama.value) {
    return '输入管理员分发的 CodeYun Ollama 访问 Key'
  }
  if (currentProviderIsCodex.value) {
    return '输入管理员分发的 CodeYun Codex 访问 Token'
  }
  return currentProviderRequiresApiKey.value ? '输入新 Key 后点击保存' : '可留空'
})
const currentProviderKeyHelpVisible = computed(() => currentProviderIsOllama.value || currentProviderIsCodex.value)
const currentProviderKeyHelpTitle = computed(() => currentProviderIsCodex.value ? 'Codex CLI 访问 Token' : 'Ollama 访问 Key')
const currentProviderNativeKeyHelpText = computed(() => (
  currentProviderIsCodex.value
    ? 'Codex CLI 本身不需要这里的 Token。'
    : 'Ollama 原生接口本身不需要这里的 Key。'
))
const currentProviderAccessPolicyHelpText = computed(() => (
  currentProviderIsCodex.value
    ? '这是 CodeYun 在分发调用本机 Codex CLI 时增加的一层权限控制。管理员维护有效 Token，用户保存分发到自己的 Token。'
    : '这是 CodeYun 在调用本机 Ollama 前增加的一层权限控制。管理员维护有效 Key，用户保存分发到自己的 Key。'
))
const currentProviderDisabled = computed(() => Boolean(currentProvider.value && aiProviderStore.isProviderDisabled(currentProvider.value.id)))
const currentProviderDisabledReason = computed(() => (
  currentProvider.value ? aiProviderStore.getProviderConfig(currentProvider.value.id).disabledReason || '已停用' : ''
))
const canToggleCurrentProviderDisabled = computed(() => Boolean(
  isAuthenticated.value && currentProvider.value && aiProviderStore.getProviderConfig(currentProvider.value.id).hasAccountConfig
))

const currentProviderSharingLabel = computed(() => {
  if (currentProviderSharingMode.value === 'public') {
    return '向所有登录用户开放'
  }
  if (currentProvider.value?.is_custom) {
    return '仅自己'
  }
  return ''
})
const customProviderKindOptions = computed(() => {
  const items = [{ label: 'OpenAI兼容', value: 'openai_compatible' }]
  if (isAdmin.value) {
    items.push({ label: 'Codex CLI', value: 'codex_cli' })
  }
  return items
})
const customProviderVisibilityOptions = [
  { label: '仅自己', value: 'private' },
  { label: '全开放', value: 'public' },
]
const customProviderConnectionLabel = computed(() => customProviderDraft.kind === 'codex_cli' ? '命令' : '地址')
const customProviderConnectionPlaceholder = computed(() => {
  if (customProviderDraft.kind === 'codex_cli') {
    return `默认 ${DEFAULT_CODEX_COMMAND}，也可以填 codex -p myprofile`
  }
  return '例如 https://example.com/v1'
})
const customProviderNamePlaceholder = computed(() => (
  customProviderDraft.kind === 'codex_cli' ? '例如我的 Codex' : '例如我的中转站'
))
const customProviderDefaultModelPlaceholder = computed(() => (
  customProviderDraft.kind === 'codex_cli'
    ? `默认已填 ${DEFAULT_CODEX_MODEL}`
    : '可选，留空后再在配置页单独填写'
))
const currentAppDefinition = computed(() => aiAppStore.getDefinition(selectedAppId.value))
const currentAppDescription = computed(() => currentAppDefinition.value?.description?.trim() || '')
const currentAppConfig = computed(() => aiAppStore.getAppConfig(selectedAppId.value))
const resolvedCurrentAppProviderId = computed(() =>
  currentAppConfig.value.provider.trim()
  || aiProviderStore.defaultProviderId
  || providers.value[0]?.id
  || ''
)
const currentAppProviderId = computed({
  get: () => currentAppConfig.value.provider.trim() || resolvedCurrentAppProviderId.value,
  set: (value: string) => {
    void aiAppStore.updateAppConfig(selectedAppId.value, {
      provider: value,
      model: currentAppConfig.value.provider.trim() === value ? currentAppConfig.value.model : '',
    })
  },
})
const diaryTasks = [{ id: 'summary', label: '日记总结模型' }, { id: 'taxonomy', label: '笔记分类模型' }, { id: 'month-title', label: '月份标题模型' }, { id: 'year-title', label: '年度标题模型' }]
const setDiaryTaskModel = (task: string, model: string) => {
  void aiAppStore.updateAppConfig(selectedAppId.value, {
    task_models: { ...currentAppConfig.value.task_models, [task]: model || '' },
  })
}
const currentAppModel = computed({
  get: () => currentAppConfig.value.model,
  set: (value: string) => {
    void aiAppStore.updateAppConfig(selectedAppId.value, { model: value })
  },
})
const currentAppProvider = computed(() => aiProviderStore.getProviderById(resolvedCurrentAppProviderId.value))
const currentAppModelOptions = computed(() => (
  resolvedCurrentAppProviderId.value
    ? aiProviderStore.getEffectiveModels(resolvedCurrentAppProviderId.value)
    : []
))
const currentAppEffectiveModel = computed(() => currentAppConfig.value.model.trim() || currentAppModelOptions.value[0] || '')
const followsAccountModel = (providerId: string) => ['codex', 'codex-cli', 'custom-codex-cli'].includes(providerId)
const currentAppIsReady = computed(() => followsAccountModel(resolvedCurrentAppProviderId.value) || (
  Boolean(resolvedCurrentAppProviderId.value)
  && Boolean(currentAppEffectiveModel.value)
  && aiProviderStore.hasEffectiveConnection(resolvedCurrentAppProviderId.value)
))

const currentBaseUrl = computed({
  get: () => aiProviderStore.getProviderConfig(selectedProviderId.value).baseUrl,
  set: (value: string) => {
    aiProviderStore.updateProviderConfig(selectedProviderId.value, { baseUrl: value })
  },
})

const currentBaseUrlInput = computed({
  get: () => getBaseUrlDraft(selectedProviderId.value),
  set: (value: string) => {
    setBaseUrlDraft(selectedProviderId.value, value)
  },
})

const currentApiKeyInput = computed({
  get: () => getApiKeyDraft(selectedProviderId.value),
  set: (value: string) => {
    setApiKeyDraft(selectedProviderId.value, value)
  },
})

const currentPreferredModels = computed(() => aiProviderStore.getProviderConfig(selectedProviderId.value).preferredModels)
const currentNewModelInput = computed({
  get: () => getNewModelDraft(selectedProviderId.value),
  set: (value: string) => {
    setNewModelDraft(selectedProviderId.value, value)
  },
})

watch(
  () => [isAuthenticated.value, isAdmin.value],
  async () => {
    await loadProvidersAndStatus()
  }
)

watch(assetMode, value => {
  saveAssetMode(value)
})

watch(
  appDefinitionTree,
  groups => {
    const nextExpanded = new Set(expandedAppGroups.value)
    if (!nextExpanded.size) {
      groups.forEach(group => nextExpanded.add(group.key))
    }
    const knownKeys = new Set(groups.map(group => group.key))
    for (const key of Array.from(nextExpanded)) {
      if (!knownKeys.has(key)) {
        nextExpanded.delete(key)
      }
    }
    expandedAppGroups.value = nextExpanded
    if (!groups.some(group => group.children.some(item => item.id === selectedAppId.value))) {
      selectedAppId.value = groups[0]?.children[0]?.id || 'note-taxonomy'
    }
  },
  { immediate: true },
)

watch(
  () => [
    assetMode.value,
    appDefinitionTree.value.map(group => `${group.key}:${group.children.map(item => item.id).join(',')}`).join('|'),
    Array.from(expandedAppGroups.value).sort().join(','),
  ] as const,
  () => {
    void initAppTreeSortable()
  },
  { immediate: true },
)

watch(
  () => customProviderDraft.kind,
  kind => {
    if (kind !== 'codex_cli') {
      return
    }
    if (!customProviderDraft.baseUrl.trim()) {
      customProviderDraft.baseUrl = DEFAULT_CODEX_COMMAND
    }
    if (!customProviderDraft.defaultModel.trim()) {
      customProviderDraft.defaultModel = DEFAULT_CODEX_MODEL
    }
  }
)

onMounted(async () => {
  await loadProvidersAndStatus()
})

onUpdated(() => {
  if (assetMode.value === 'apps') {
    void initAppTreeSortable()
  }
})

onBeforeUnmount(() => {
  destroyAppTreeSortable()
})

useSortableList({
  listRef: modelListRef,
  getDeps: () => [selectedProviderId.value, currentPreferredModels.value.length] as const,
  isEnabled: () => currentPreferredModels.value.length > 1 && !currentProviderHasKeyModels.value,
  ghostClass: 'model-list-ghost',
  onReorder: (oldIndex, newIndex) => reorderPreferredModel(oldIndex, newIndex),
})

useSortableList({
  listRef: providerListRef,
  getDeps: () => [assetMode.value, visibleProviders.value.map(provider => provider.id).join('|')] as const,
  isEnabled: () => isAuthenticated.value && visibleProviders.value.length > 1,
  handle: '.provider-card',
  draggable: '.provider-card',
  ghostClass: 'model-list-ghost',
  onReorder: (oldIndex, newIndex) => reorderProviderCard(oldIndex, newIndex),
})

interface ResourceChannel {
  providerId: string
  label: string
  available: boolean
}

interface ResourceRow {
  key: string
  label: string
  channels: ResourceChannel[]
}

interface ResourceSortableRow extends ResourceRow {
  sortBase: string
  isSnapshot: boolean
}

interface ResourceGroup {
  vendor: string
  /** 显示中的行 */
  rows: ResourceRow[]
  /** 该厂家全部模型（含已隐藏），供齿轮勾选清单使用 */
  allRows: ResourceRow[]
}

interface ResourceTableRow extends ResourceRow {
  vendor: string
  vendorRowSpan: number
  vendorModels: ResourceRow[]
  /** 厂家全部模型都隐藏时保留的占位行 */
  placeholder: boolean
}

const RESOURCE_VENDOR_RULES: Array<[RegExp, string]> = [
  [/^claude/, 'Anthropic'],
  [/^(gpt|o[134](?![a-z])|codex)/, 'OpenAI'],
  [/^gemini/, 'Google'],
  [/^(qwen|qwq)/, '阿里 Qwen'],
  [/^deepseek/, 'DeepSeek'],
  [/^glm/, '智谱 GLM'],
  [/^kimi/, '月之暗面 Kimi'],
  [/^minimax/, 'MiniMax'],
  [/^grok/, 'xAI'],
  [/^mimo/, '小米 MiMo'],
  [/^(hy(?![a-z])|hunyuan)/, '腾讯混元'],
  [/^longcat/, '美团 LongCat'],
  [/^step/, '阶跃星辰'],
  [/^mistral/, 'Mistral'],
  [/^nemotron/, 'NVIDIA'],
]
const RESOURCE_OTHER_VENDOR = '其他'
// 固定排在最前的厂家，其余按模型数排序，「其他」最后
const RESOURCE_PINNED_VENDORS = ['Anthropic', 'OpenAI', 'DeepSeek', '阿里 Qwen']
// 日期快照后缀：-0902 / -2507 / -20251001 / -2025-04-14 / @20251001；快照各自成行，只用于排在主型号之后
const RESOURCE_SNAPSHOT_PATTERN = /[-_@](\d{8}|\d{4}-\d{2}-\d{2}|\d{4})$/
const resourceNameCollator = new Intl.Collator('en', { numeric: true, sensitivity: 'base' })

function resolveResourceVendor(name: string) {
  return RESOURCE_VENDOR_RULES.find(([pattern]) => pattern.test(name))?.[1] || RESOURCE_OTHER_VENDOR
}

// 只归并 OpenRouter 式厂家前缀（anthropic/claude-opus-4.6）与点/横线写法差异（4.6 与 4-6）
// 同一模型在不同渠道的叫法，归并到较规范的 id（DS 渠道的 deepseek-flash 即 OpenCode Go 的 deepseek-v4.1-flash）

function parseResourceModel(rawName: string) {
  const plainName = rawName.trim().toLowerCase().replace(/^.*\//, '')
  const name = RESOURCE_MODEL_ALIASES[plainName] || plainName
  const match = name.match(RESOURCE_SNAPSHOT_PATTERN)
  return {
    base: name,
    key: name.replace(/[._-]+/g, '-'),
    sortBase: match?.index ? name.slice(0, match.index) : name,
    isSnapshot: Boolean(match?.index),
  }
}

function toResourceSortName(name: string) {
  // claude-opus-4-6 与 claude-opus-4.6 按同一版本号排序
  return name.replace(/(\d)[-_](?=\d)/g, '$1.')
}

// 聚合表渠道列用短名：内置来源按 id 取约定简称，其余去掉「 · 后缀」只留主名
const PROVIDER_SHORT_LABELS: Record<string, string> = {
  cc: 'CC',
  ds: 'DeepSeek',
  'codex-cli': 'Codex',
  'custom-opencode-go': 'opencode',
}

function getProviderShortLabel(provider: { id: string, label: string }) {
  return PROVIDER_SHORT_LABELS[provider.id] || provider.label.split(' · ')[0].trim() || provider.label
}

const resourceGroups = computed<ResourceGroup[]>(() => {
  const rowMap = new Map<string, { label: string, sortBase: string, isSnapshot: boolean, channels: Map<string, ResourceChannel> }>()
  for (const provider of visibleProviders.value) {
    // 停用的来源不进聚合表，避免被当作可选渠道
    const models = aiProviderStore.isProviderDisabled(provider.id) ? [] : aiProviderStore.getEffectiveModels(provider.id)
    if (!models.length) {
      continue
    }
    const available = getProviderStateLabel(provider.id) === '可用'
    for (const modelName of models) {
      const parsed = parseResourceModel(String(modelName || ''))
      if (!parsed.base) {
        continue
      }
      let row = rowMap.get(parsed.key)
      if (!row) {
        row = { label: parsed.base, sortBase: parsed.sortBase, isSnapshot: parsed.isSnapshot, channels: new Map() }
        rowMap.set(parsed.key, row)
      } else if (!/\d\.\d/.test(row.label) && /\d\.\d/.test(parsed.base)) {
        // 同一型号优先显示带点的版本写法
        row.label = parsed.base
        row.sortBase = parsed.sortBase
      }
      let channel = row.channels.get(provider.id)
      if (!channel) {
        channel = { providerId: provider.id, label: getProviderShortLabel(provider), available }
        row.channels.set(provider.id, channel)
      }
    }
  }
  const groupMap = new Map<string, ResourceSortableRow[]>()
  for (const [key, row] of rowMap) {
    const vendor = resolveResourceVendor(row.label)
    if (!groupMap.has(vendor)) {
      groupMap.set(vendor, [])
    }
    groupMap.get(vendor)?.push({
      key,
      label: row.label,
      sortBase: row.sortBase,
      isSnapshot: row.isSnapshot,
      channels: orderModelChannels(key, Array.from(row.channels.values())),
    })
  }
  const hiddenKeys = hiddenModelKeySet.value
  return Array.from(groupMap.entries())
    .map(([vendor, rows]) => {
      const allRows = rows.sort((a, b) => (
        resourceNameCollator.compare(toResourceSortName(b.sortBase), toResourceSortName(a.sortBase))
        || Number(a.isSnapshot) - Number(b.isSnapshot)
        || resourceNameCollator.compare(toResourceSortName(b.label), toResourceSortName(a.label))
      ))
      return { vendor, allRows, rows: allRows.filter(row => !hiddenKeys.has(row.key)) }
    })
    .sort((a, b) => {
      const aOther = a.vendor === RESOURCE_OTHER_VENDOR
      const bOther = b.vendor === RESOURCE_OTHER_VENDOR
      if (aOther !== bOther) {
        return aOther ? 1 : -1
      }
      const aPinned = RESOURCE_PINNED_VENDORS.indexOf(a.vendor)
      const bPinned = RESOURCE_PINNED_VENDORS.indexOf(b.vendor)
      if (aPinned >= 0 || bPinned >= 0) {
        return (aPinned >= 0 ? aPinned : RESOURCE_PINNED_VENDORS.length) - (bPinned >= 0 ? bPinned : RESOURCE_PINNED_VENDORS.length)
      }
      // 按全部模型数排序，隐藏后厂家顺序不跳动
      return b.allRows.length - a.allRows.length
    })
})

const resourceRows = computed<ResourceTableRow[]>(() => resourceGroups.value.flatMap((group): ResourceTableRow[] => {
  if (!group.rows.length) {
    return [{
      key: `vendor-placeholder:${group.vendor}`,
      label: '',
      channels: [],
      vendor: group.vendor,
      vendorRowSpan: 1,
      vendorModels: group.allRows,
      placeholder: true,
    }]
  }
  return group.rows.map((row, index) => ({
    ...row,
    vendor: group.vendor,
    vendorRowSpan: index === 0 ? group.rows.length : 0,
    vendorModels: group.allRows,
    placeholder: false,
  }))
}))

const visibleResourceModelCount = computed(() => resourceRows.value.filter(row => !row.placeholder).length)

function ensureSelectedProvider() {
  const knownProviderIds = new Set(visibleProviders.value.map(provider => provider.id))
  if (selectedProviderId.value && knownProviderIds.has(selectedProviderId.value)) {
    return
  }

  selectedProviderId.value = visibleProviders.value[0]?.id || providers.value[0]?.id || aiProviderStore.defaultProviderId || 'ollama'
}

function handleProviderAssetChange(id: string) {
  assetMode.value = 'providers'
  providerOverviewActive.value = false
  void handleProviderChange(id)
}

function handleAppAssetChange(id: string) {
  assetMode.value = 'apps'
  selectedAppId.value = id
}

function handleAssetModeChange(value: string | number | boolean) {
  assetMode.value = value === 'apps' ? 'apps' : 'providers'
}

function setAppListRef(groupKey: string, el: Element | null) {
  if (el instanceof HTMLElement) {
    appListRefs.set(groupKey, el)
  } else {
    appListRefs.delete(groupKey)
  }
}

function destroyAppTreeSortable() {
  appTreeSortable?.destroy()
  appTreeSortable = null
  for (const sortable of appListSortables.values()) {
    sortable.destroy()
  }
  appListSortables = new Map()
}

async function initAppTreeSortable() {
  destroyAppTreeSortable()
  if (assetMode.value !== 'apps') {
    return
  }
  await nextTick()
  if (appTreeRef.value && appDefinitionTree.value.length > 1) {
    appTreeSortable = Sortable.create(appTreeRef.value, {
      draggable: '.app-tree-group',
      handle: '.app-group-order-handle',
      animation: 150,
      ghostClass: 'app-tree-ghost',
      onEnd: ({ oldIndex, newIndex }) => {
        if (oldIndex == null || newIndex == null || oldIndex === newIndex) {
          return
        }
        reorderAppGroup(oldIndex, newIndex)
      },
    })
  }
  for (const group of appDefinitionTree.value) {
    const listEl = appListRefs.get(group.key)
    if (!listEl || group.children.length <= 1) {
      continue
    }
    appListSortables.set(group.key, Sortable.create(listEl, {
      draggable: '.app-tree-item',
      handle: '.app-item-order-handle',
      animation: 150,
      ghostClass: 'app-tree-ghost',
      onEnd: ({ oldIndex, newIndex }) => {
        if (oldIndex == null || newIndex == null || oldIndex === newIndex) {
          return
        }
        reorderAppDefinition(group.key, oldIndex, newIndex)
      },
    }))
  }
}

function persistAppTreeOrder() {
  saveAppTreeOrder(appGroupOrder.value, appItemOrders.value)
}

function reorderAppGroup(oldIndex: number, newIndex: number) {
  appGroupOrder.value = moveItem(appDefinitionTree.value.map(group => group.key), oldIndex, newIndex)
  persistAppTreeOrder()
}

function reorderAppDefinition(groupKey: string, oldIndex: number, newIndex: number) {
  const group = appDefinitionTree.value.find(item => item.key === groupKey)
  if (!group) {
    return
  }
  appItemOrders.value = {
    ...appItemOrders.value,
    [groupKey]: moveItem(group.children.map(item => item.id), oldIndex, newIndex),
  }
  persistAppTreeOrder()
}

function isAppGroupExpanded(key: string) {
  return expandedAppGroups.value.has(key)
}

function toggleAppGroup(key: string) {
  const nextExpanded = new Set(expandedAppGroups.value)
  if (nextExpanded.has(key)) {
    nextExpanded.delete(key)
  } else {
    nextExpanded.add(key)
  }
  expandedAppGroups.value = nextExpanded
}

function getBaseUrlDraft(providerId: string) {
  if (!providerId) {
    return ''
  }
  if (!(providerId in baseUrlDrafts)) {
    baseUrlDrafts[providerId] = ''
  }
  return baseUrlDrafts[providerId]
}

function setBaseUrlDraft(providerId: string, value: string) {
  if (!providerId) {
    return
  }
  baseUrlDrafts[providerId] = value
}

function getApiKeyDraft(providerId: string) {
  if (!providerId) {
    return ''
  }
  if (!(providerId in apiKeyDrafts)) {
    apiKeyDrafts[providerId] = aiProviderStore.getProviderConfig(providerId).apiKey || ''
  }
  return apiKeyDrafts[providerId]
}

function setApiKeyDraft(providerId: string, value: string) {
  if (!providerId) {
    return
  }
  apiKeyDrafts[providerId] = value
}

function getNewModelDraft(providerId: string) {
  if (!providerId) {
    return ''
  }
  if (!(providerId in newModelDrafts)) {
    newModelDrafts[providerId] = ''
  }
  return newModelDrafts[providerId]
}

function setNewModelDraft(providerId: string, value: string) {
  if (!providerId) {
    return
  }
  newModelDrafts[providerId] = value
}

async function loadProvidersAndStatus() {
  try {
    await aiProviderStore.loadProviders(isAuthenticated.value)
    await aiAppStore.loadAppConfigs(isAuthenticated.value)
    await loadHiddenProviders()
    await loadHiddenModels()
    await loadModelChannelOrder()
    ensureSelectedProvider()
    getBaseUrlDraft(selectedProviderId.value)
    getApiKeyDraft(selectedProviderId.value)
    getNewModelDraft(selectedProviderId.value)
    await syncSystemAccessKeysForSelection()
    await refreshStatus(selectedProviderId.value)
  } catch (error) {
    const message = getErrorMessage(error)
    status.available = false
    status.error = message
  }
}

function getProviderSummaryModel(providerId: string) {
  const models = aiProviderStore.getEffectiveModels(providerId)
  if (!models.length) {
    return '未预设模型'
  }
  if (models.length === 1) {
    return models[0]
  }
  return `${models[0]} 等 ${models.length} 个`
}

function getAppSummaryModel(appId: string) {
  const config = aiAppStore.getAppConfig(appId)
  const providerId = config.provider.trim() || aiProviderStore.defaultProviderId || providers.value[0]?.id || ''
  const provider = aiProviderStore.getProviderById(providerId)
  const resolvedModel = config.model.trim() || (providerId ? aiProviderStore.getEffectiveModel(providerId) : '')
  if (!provider && !resolvedModel) {
    return '未绑定来源'
  }
  if (!provider) {
    return resolvedModel || '未绑定来源'
  }
  if (!resolvedModel) {
    return `${provider.label} / ${followsAccountModel(providerId) ? '跟随账号默认模型' : '未选模型'}`
  }
  return `${provider.label} / ${resolvedModel}`
}

function getProviderStateLabel(providerId: string) {
  if (aiProviderStore.isProviderDisabled(providerId)) {
    return '已停用'
  }
  if (currentProvider.value?.id === providerId && status.available) {
    return '可用'
  }
  if (aiProviderStore.hasEffectiveConnection(providerId) && aiProviderStore.getEffectiveModels(providerId).length) {
    return '可用'
  }
  return '待配置'
}

function getProviderStateClass(providerId: string) {
  const label = getProviderStateLabel(providerId)
  if (label === '可用') {
    return 'is-ready'
  }
  if (label === '已停用') {
    return 'is-neutral'
  }
  return 'is-pending'
}

function getAppStateLabel(appId: string) {
  const config = aiAppStore.getAppConfig(appId)
  if (!config.enabled) {
    return '已停用'
  }
  const providerId = config.provider.trim() || aiProviderStore.defaultProviderId || providers.value[0]?.id || ''
  const modelName = config.model.trim() || (providerId ? aiProviderStore.getEffectiveModel(providerId) : '')
  if (followsAccountModel(providerId) || providerId && modelName && aiProviderStore.hasEffectiveConnection(providerId)) {
    return '已就绪'
  }
  return '待配置'
}

function getAppStateClass(appId: string) {
  const label = getAppStateLabel(appId)
  if (label === '已就绪') {
    return 'is-connected'
  }
  if (label === '已停用') {
    return 'is-neutral'
  }
  return 'is-pending'
}

function getCurrentAppStatusLabel() {
  return getAppStateLabel(selectedAppId.value)
}

function getCurrentAppStatusType() {
  const label = getCurrentAppStatusLabel()
  if (label === '已就绪') {
    return 'success'
  }
  if (label === '已停用') {
    return 'info'
  }
  return 'warning'
}

function clearCurrentAppModel() {
  void aiAppStore.updateAppConfig(selectedAppId.value, { model: '' })
}

async function handleProviderChange(providerId: string) {
  clearInlineEditState()
  selectedProviderId.value = providerId
  getBaseUrlDraft(providerId)
  getApiKeyDraft(providerId)
  getNewModelDraft(providerId)
  await syncSystemAccessKeysForSelection()
  await refreshStatus(providerId)
}

function clearOllamaAccessKeyState() {
  ollamaAccessKeys.value = []
  for (const keyId of Object.keys(ollamaAccessKeyPlaintexts)) {
    delete ollamaAccessKeyPlaintexts[keyId]
  }
  for (const keyId of Object.keys(ollamaAccessKeyPlaintextVisible)) {
    delete ollamaAccessKeyPlaintextVisible[keyId]
  }
}

function clearCodexAccessKeyState() {
  codexAccessKeys.value = []
  for (const keyId of Object.keys(codexAccessKeyPlaintexts)) {
    delete codexAccessKeyPlaintexts[keyId]
  }
  for (const keyId of Object.keys(codexAccessKeyPlaintextVisible)) {
    delete codexAccessKeyPlaintextVisible[keyId]
  }
}

async function syncSystemAccessKeysForSelection() {
  await syncOllamaAccessKeysForSelection()
  await syncCodexAccessKeysForSelection()
}

async function syncOllamaAccessKeysForSelection() {
  if (!isAdmin.value || !currentProviderIsOllama.value) {
    clearOllamaAccessKeyState()
    return
  }
  await loadOllamaAccessKeys()
}

async function syncCodexAccessKeysForSelection() {
  if (!isAdmin.value || !currentProviderIsCodex.value || !currentProviderCanManage.value) {
    clearCodexAccessKeyState()
    return
  }
  await loadCodexAccessKeys()
}

async function loadOllamaAccessKeys() {
  if (!isAdmin.value || !currentProviderIsOllama.value) {
    clearOllamaAccessKeyState()
    return
  }

  ollamaAccessKeysLoading.value = true
  try {
    const payload = await fetchAiChatOllamaAccessKeys()
    ollamaAccessKeys.value = payload.items
  } catch (error) {
    clearOllamaAccessKeyState()
    ElMessage.error(getErrorMessage(error))
  } finally {
    ollamaAccessKeysLoading.value = false
  }
}

async function loadCodexAccessKeys() {
  if (!isAdmin.value || !currentProviderIsCodex.value || !currentProviderCanManage.value) {
    clearCodexAccessKeyState()
    return
  }

  codexAccessKeysLoading.value = true
  try {
    const payload = await fetchAiChatCodexAccessKeys()
    codexAccessKeys.value = payload.items
  } catch (error) {
    clearCodexAccessKeyState()
    ElMessage.error(getErrorMessage(error))
  } finally {
    codexAccessKeysLoading.value = false
  }
}

function getOllamaAccessKeyPlaintext(keyId: string) {
  return ollamaAccessKeyPlaintexts[keyId] || ''
}

function isOllamaAccessKeyPlaintextVisible(keyId: string) {
  return Boolean(ollamaAccessKeyPlaintextVisible[keyId])
}

function isCodexAccessKeyPlaintextVisible(keyId: string) {
  return Boolean(codexAccessKeyPlaintextVisible[keyId])
}

function getOllamaAccessKeyDisplayValue(keyId: string, maskedValue: string) {
  return isOllamaAccessKeyPlaintextVisible(keyId)
    ? getOllamaAccessKeyPlaintext(keyId) || maskedValue
    : maskedValue
}

function getCodexAccessKeyDisplayValue(keyId: string, maskedValue: string) {
  return isCodexAccessKeyPlaintextVisible(keyId)
    ? getCodexAccessKeyPlaintext(keyId) || maskedValue
    : maskedValue
}

function getCurrentSystemAccessKeyDisplayValue(keyId: string, maskedValue: string) {
  if (currentProviderUsesSystemCodexKeys.value) {
    return getCodexAccessKeyDisplayValue(keyId, maskedValue)
  }
  return getOllamaAccessKeyDisplayValue(keyId, maskedValue)
}

function getCurrentProviderActiveSavedKey() {
  return currentProviderSavedKeys.value.find(savedKey => savedKey.is_active) || null
}

function findCurrentProviderSavedKeyByMask(maskedValue: string) {
  const normalizedMask = maskedValue.trim()
  if (!normalizedMask) {
    return null
  }
  const matches = currentProviderSavedKeys.value.filter(savedKey => savedKey.masked_value === normalizedMask)
  if (!matches.length) {
    return null
  }
  return [...matches].sort((left, right) => (right.updated_at || 0) - (left.updated_at || 0))[0] || null
}

function isOllamaAccessKeyActive(accessKey: AiChatOllamaAccessKeySummary) {
  return getCurrentProviderActiveSavedKey()?.masked_value === accessKey.masked_value
}

function isCodexAccessKeyActive(accessKey: AiChatCodexAccessKeySummary) {
  return getCurrentProviderActiveSavedKey()?.masked_value === accessKey.masked_value
}

function isCurrentSystemAccessKeyActive(accessKey: AiChatSystemAccessKeySummary) {
  return getCurrentProviderActiveSavedKey()?.masked_value === accessKey.masked_value
}

function isCurrentSystemAccessKeyPlaintextVisible(keyId: string) {
  if (currentProviderUsesSystemCodexKeys.value) {
    return isCodexAccessKeyPlaintextVisible(keyId)
  }
  return isOllamaAccessKeyPlaintextVisible(keyId)
}

function isCurrentSystemAccessKeyRevealing(keyId: string) {
  return currentProviderUsesSystemCodexKeys.value
    ? revealingCodexAccessKeyId.value === keyId
    : revealingOllamaAccessKeyId.value === keyId
}

function isCurrentSystemAccessKeyDeleting(keyId: string) {
  return currentProviderUsesSystemCodexKeys.value
    ? deletingCodexAccessKeyId.value === keyId
    : deletingOllamaAccessKeyId.value === keyId
}

function getCodexAccessKeyPlaintext(keyId: string) {
  return codexAccessKeyPlaintexts[keyId] || ''
}

function buildProviderApiKeyPlaintextKey(providerId: string, keyId: string) {
  return `${providerId}::${keyId}`
}

function getProviderApiKeyPlaintext(providerId: string, keyId: string) {
  return providerApiKeyPlaintexts[buildProviderApiKeyPlaintextKey(providerId, keyId)] || ''
}

function getCurrentProviderKeyPlaintext(keyId: string) {
  return getProviderApiKeyPlaintext(selectedProviderId.value, keyId)
}

function isProviderKeyPlaintextVisible(providerId: string, keyId: string) {
  return Boolean(providerApiKeyPlaintextVisible[buildProviderApiKeyPlaintextKey(providerId, keyId)])
}

function isCurrentProviderKeyPlaintextVisible(keyId: string) {
  return isProviderKeyPlaintextVisible(selectedProviderId.value, keyId)
}

function getCurrentProviderKeyDisplayValue(keyId: string, maskedValue: string) {
  return isCurrentProviderKeyPlaintextVisible(keyId)
    ? getCurrentProviderKeyPlaintext(keyId) || maskedValue
    : maskedValue
}

function clearCurrentProviderApiKeyPlaintexts() {
  const prefix = `${selectedProviderId.value}::`
  for (const key of Object.keys(providerApiKeyPlaintexts)) {
    if (key.startsWith(prefix)) {
      delete providerApiKeyPlaintexts[key]
    }
  }
  for (const key of Object.keys(providerApiKeyPlaintextVisible)) {
    if (key.startsWith(prefix)) {
      delete providerApiKeyPlaintextVisible[key]
    }
  }
}

function clearInlineEditState() {
  editingProviderBaseUrlId.value = ''
  savingProviderBaseUrlId.value = ''
  providerBaseUrlEditDraft.value = ''
  providerBaseUrlEditOriginal.value = ''
  editingProviderKeyId.value = ''
  savingProviderKeyId.value = ''
  providerKeyEditDraft.value = ''
  providerKeyEditOriginal.value = ''
  editingPreferredModelIndex.value = null
  savingPreferredModelIndex.value = null
  preferredModelEditDraft.value = ''
  preferredModelEditOriginal.value = ''
}

function isEditingCurrentProviderBaseUrl(baseUrlId: string) {
  return editingProviderBaseUrlId.value === baseUrlId
}

function startEditCurrentProviderBaseUrl(savedBaseUrl: AiChatSavedBaseUrlSummary) {
  if (!isAuthenticated.value || currentProviderConnectionReadonly.value || !savedBaseUrl.id) {
    return
  }

  editingProviderKeyId.value = ''
  editingPreferredModelIndex.value = null
  providerBaseUrlEditOriginal.value = savedBaseUrl.value
  providerBaseUrlEditDraft.value = savedBaseUrl.value
  editingProviderBaseUrlId.value = savedBaseUrl.id
}

function cancelEditCurrentProviderBaseUrl(baseUrlId?: string) {
  if (baseUrlId && editingProviderBaseUrlId.value !== baseUrlId) {
    return
  }
  editingProviderBaseUrlId.value = ''
  providerBaseUrlEditDraft.value = ''
  providerBaseUrlEditOriginal.value = ''
}

async function finishEditCurrentProviderBaseUrl(baseUrlId: string) {
  if (!isAuthenticated.value || !selectedProviderId.value || editingProviderBaseUrlId.value !== baseUrlId) {
    return
  }
  if (savingProviderBaseUrlId.value === baseUrlId) {
    return
  }

  const normalizedBaseUrl = providerBaseUrlEditDraft.value.trim()
  if (!normalizedBaseUrl) {
    ElMessage.warning('地址不能为空')
    return
  }
  if (normalizedBaseUrl === providerBaseUrlEditOriginal.value.trim()) {
    cancelEditCurrentProviderBaseUrl(baseUrlId)
    return
  }

  const providerId = selectedProviderId.value
  let saved = false
  savingProviderBaseUrlId.value = baseUrlId
  try {
    await aiProviderStore.updateProviderBaseUrl(providerId, baseUrlId, normalizedBaseUrl)
    saved = true
    ElMessage.success('已更新地址')
    await refreshStatus(providerId)
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    savingProviderBaseUrlId.value = ''
    if (saved) {
      cancelEditCurrentProviderBaseUrl(baseUrlId)
    }
  }
}

function isEditingCurrentProviderKey(keyId: string) {
  return editingProviderKeyId.value === keyId
}

async function startEditCurrentProviderKey(savedKey: AiChatSavedApiKeySummary) {
  const providerId = selectedProviderId.value
  if (!isAuthenticated.value || !providerId || !savedKey.id) {
    return
  }
  if (revealingProviderKeyId.value === savedKey.id) {
    return
  }

  editingProviderBaseUrlId.value = ''
  editingPreferredModelIndex.value = null
  revealingProviderKeyId.value = savedKey.id
  try {
    const detail = await revealAiChatProviderKey(providerId, savedKey.id)
    if (selectedProviderId.value !== providerId) {
      return
    }
    const plaintextKey = buildProviderApiKeyPlaintextKey(providerId, savedKey.id)
    providerApiKeyPlaintexts[plaintextKey] = detail.plaintext_value
    providerKeyEditOriginal.value = detail.plaintext_value
    providerKeyEditDraft.value = detail.plaintext_value
    editingProviderKeyId.value = savedKey.id
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    revealingProviderKeyId.value = ''
  }
}

function cancelEditCurrentProviderKey(keyId?: string) {
  if (keyId && editingProviderKeyId.value !== keyId) {
    return
  }
  editingProviderKeyId.value = ''
  providerKeyEditDraft.value = ''
  providerKeyEditOriginal.value = ''
}

async function finishEditCurrentProviderKey(keyId: string) {
  if (!isAuthenticated.value || !selectedProviderId.value || editingProviderKeyId.value !== keyId) {
    return
  }
  if (savingProviderKeyId.value === keyId) {
    return
  }

  const normalizedApiKey = providerKeyEditDraft.value.trim()
  if (!normalizedApiKey) {
    ElMessage.warning('API Key 不能为空')
    return
  }
  if (normalizedApiKey === providerKeyEditOriginal.value.trim()) {
    cancelEditCurrentProviderKey(keyId)
    return
  }

  const providerId = selectedProviderId.value
  let saved = false
  savingProviderKeyId.value = keyId
  try {
    await aiProviderStore.updateProviderKey(providerId, keyId, normalizedApiKey)
    const plaintextKey = buildProviderApiKeyPlaintextKey(providerId, keyId)
    delete providerApiKeyPlaintexts[plaintextKey]
    delete providerApiKeyPlaintextVisible[plaintextKey]
    saved = true
    ElMessage.success('已更新 API Key')
    await refreshStatus(providerId)
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    savingProviderKeyId.value = ''
    if (saved) {
      cancelEditCurrentProviderKey(keyId)
    }
  }
}

function isEditingPreferredModel(index: number) {
  return editingPreferredModelIndex.value === index
}

function startEditPreferredModel(index: number, modelName: string) {
  if (!selectedProviderId.value) {
    return
  }

  editingProviderBaseUrlId.value = ''
  editingProviderKeyId.value = ''
  preferredModelEditOriginal.value = modelName
  preferredModelEditDraft.value = modelName
  editingPreferredModelIndex.value = index
}

function cancelEditPreferredModel(index?: number) {
  if (typeof index === 'number' && editingPreferredModelIndex.value !== index) {
    return
  }
  editingPreferredModelIndex.value = null
  preferredModelEditDraft.value = ''
  preferredModelEditOriginal.value = ''
}

async function finishEditPreferredModel(index: number) {
  if (!selectedProviderId.value || editingPreferredModelIndex.value !== index) {
    return
  }
  if (savingPreferredModelIndex.value === index) {
    return
  }

  const normalizedModelName = preferredModelEditDraft.value.trim()
  if (!normalizedModelName) {
    ElMessage.warning('模型名不能为空')
    return
  }
  if (normalizedModelName === preferredModelEditOriginal.value.trim()) {
    cancelEditPreferredModel(index)
    return
  }

  let saved = false
  savingPreferredModelIndex.value = index
  try {
    await updatePreferredModel(index, normalizedModelName)
    saved = true
  } finally {
    savingPreferredModelIndex.value = null
    if (saved) {
      cancelEditPreferredModel(index)
    }
  }
}

async function createOllamaAccessKeyWithPrompt() {
  if (!isAdmin.value) {
    return
  }

  generatingOllamaAccessKey.value = true
  try {
    const created = await createAiChatOllamaAccessKey()
    ollamaAccessKeyPlaintexts[created.id] = created.plaintext_value
    ollamaAccessKeyPlaintextVisible[created.id] = false
    await loadOllamaAccessKeys()
    ElMessage.success('已生成新的访问 Key')
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    generatingOllamaAccessKey.value = false
  }
}

async function createCodexAccessKeyWithPrompt() {
  if (!isAdmin.value || !currentProviderCanManage.value) {
    return
  }

  generatingCodexAccessKey.value = true
  try {
    const created = await createAiChatCodexAccessKey()
    codexAccessKeyPlaintexts[created.id] = created.plaintext_value
    codexAccessKeyPlaintextVisible[created.id] = false
    await loadCodexAccessKeys()
    ElMessage.success('已生成新的访问 Token')
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    generatingCodexAccessKey.value = false
  }
}

async function revealCurrentOllamaAccessKey(keyId: string) {
  if (!isAdmin.value || !keyId) {
    return ''
  }
  if (ollamaAccessKeyPlaintexts[keyId]) {
    return ollamaAccessKeyPlaintexts[keyId]
  }

  revealingOllamaAccessKeyId.value = keyId
  try {
    const detail = await revealAiChatOllamaAccessKey(keyId)
    ollamaAccessKeyPlaintexts[keyId] = detail.plaintext_value
    return detail.plaintext_value
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
    return ''
  } finally {
    revealingOllamaAccessKeyId.value = ''
  }
}

async function toggleCurrentOllamaAccessKeyPlaintext(keyId: string) {
  if (!isAdmin.value || !keyId) {
    return
  }
  if (ollamaAccessKeyPlaintextVisible[keyId]) {
    ollamaAccessKeyPlaintextVisible[keyId] = false
    return
  }
  const plaintext = await revealCurrentOllamaAccessKey(keyId)
  if (plaintext) {
    ollamaAccessKeyPlaintextVisible[keyId] = true
  }
}

async function revealCurrentCodexAccessKey(keyId: string) {
  if (!isAdmin.value || !keyId) {
    return ''
  }
  if (codexAccessKeyPlaintexts[keyId]) {
    return codexAccessKeyPlaintexts[keyId]
  }

  revealingCodexAccessKeyId.value = keyId
  try {
    const detail = await revealAiChatCodexAccessKey(keyId)
    codexAccessKeyPlaintexts[keyId] = detail.plaintext_value
    return detail.plaintext_value
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
    return ''
  } finally {
    revealingCodexAccessKeyId.value = ''
  }
}

async function toggleCurrentCodexAccessKeyPlaintext(keyId: string) {
  if (!isAdmin.value || !keyId) {
    return
  }
  if (codexAccessKeyPlaintextVisible[keyId]) {
    codexAccessKeyPlaintextVisible[keyId] = false
    return
  }
  const plaintext = await revealCurrentCodexAccessKey(keyId)
  if (plaintext) {
    codexAccessKeyPlaintextVisible[keyId] = true
  }
}

async function toggleCurrentSystemAccessKeyPlaintext(keyId: string) {
  if (currentProviderUsesSystemCodexKeys.value) {
    await toggleCurrentCodexAccessKeyPlaintext(keyId)
    return
  }
  await toggleCurrentOllamaAccessKeyPlaintext(keyId)
}

async function toggleCurrentProviderKeyPlaintext(keyId: string) {
  const providerId = selectedProviderId.value
  if (!isAuthenticated.value || !providerId || !keyId) {
    return
  }

  const plaintextKey = buildProviderApiKeyPlaintextKey(providerId, keyId)
  if (providerApiKeyPlaintextVisible[plaintextKey]) {
    providerApiKeyPlaintextVisible[plaintextKey] = false
    return
  }

  if (providerApiKeyPlaintexts[plaintextKey]) {
    providerApiKeyPlaintextVisible[plaintextKey] = true
    return
  }

  revealingProviderKeyId.value = keyId
  try {
    const detail = await revealAiChatProviderKey(providerId, keyId)
    providerApiKeyPlaintexts[plaintextKey] = detail.plaintext_value
    providerApiKeyPlaintextVisible[plaintextKey] = true
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    revealingProviderKeyId.value = ''
  }
}

async function deleteCurrentOllamaAccessKey(accessKey: AiChatOllamaAccessKeySummary) {
  if (!isAdmin.value || !accessKey.id) {
    return
  }

  try {
    await ElMessageBox.confirm('将删除这把系统访问 Key。已经分发出去的用户将无法继续使用它。', '删除系统访问 Key', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }

  const providerId = selectedProviderId.value
  deletingOllamaAccessKeyId.value = accessKey.id
  try {
    await deleteAiChatOllamaAccessKey(accessKey.id)
    delete ollamaAccessKeyPlaintexts[accessKey.id]
    delete ollamaAccessKeyPlaintextVisible[accessKey.id]
    if (providerId && currentProviderIsOllama.value) {
      const savedKeys = currentProviderSavedKeys.value.filter(savedKey => savedKey.masked_value === accessKey.masked_value)
      for (const savedKey of savedKeys) {
        await aiProviderStore.deleteProviderKey(providerId, savedKey.id)
      }
    }
    await loadOllamaAccessKeys()
    ElMessage.success('已删除系统访问 Key')
    await refreshStatus(providerId)
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    deletingOllamaAccessKeyId.value = ''
  }
}

async function deleteCurrentCodexAccessKey(accessKey: AiChatCodexAccessKeySummary) {
  if (!isAdmin.value || !accessKey.id) {
    return
  }

  try {
    await ElMessageBox.confirm('将删除这把系统访问 Token。已经分发出去的用户将无法继续使用它。', '删除系统访问 Token', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }

  const providerId = selectedProviderId.value
  deletingCodexAccessKeyId.value = accessKey.id
  try {
    await deleteAiChatCodexAccessKey(accessKey.id)
    delete codexAccessKeyPlaintexts[accessKey.id]
    delete codexAccessKeyPlaintextVisible[accessKey.id]
    if (providerId && currentProviderIsCodex.value) {
      const savedKeys = currentProviderSavedKeys.value.filter(savedKey => savedKey.masked_value === accessKey.masked_value)
      for (const savedKey of savedKeys) {
        await aiProviderStore.deleteProviderKey(providerId, savedKey.id)
      }
    }
    await loadCodexAccessKeys()
    ElMessage.success('已删除系统访问 Token')
    await refreshStatus(providerId)
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    deletingCodexAccessKeyId.value = ''
  }
}

async function deleteCurrentSystemAccessKey(accessKey: AiChatSystemAccessKeySummary) {
  if (currentProviderUsesSystemCodexKeys.value) {
    await deleteCurrentCodexAccessKey(accessKey as AiChatCodexAccessKeySummary)
    return
  }
  await deleteCurrentOllamaAccessKey(accessKey as AiChatOllamaAccessKeySummary)
}

async function saveCurrentProviderConfig(options: { includeApiKey?: boolean; silent?: boolean; apiKey?: string; baseUrl?: string | null } = {}) {
  if (!isAuthenticated.value || !selectedProviderId.value) {
    return
  }

  const includeApiKey = options.includeApiKey ?? true
  const silent = options.silent ?? false
  const normalizedApiKey = includeApiKey ? (options.apiKey ?? '').trim() : ''
  if (includeApiKey) {
    aiProviderStore.updateProviderConfig(selectedProviderId.value, { apiKey: normalizedApiKey })
  }
  savingProviderConfig.value = true
  try {
    const hadDraftApiKey = includeApiKey && Boolean(normalizedApiKey)
    await aiProviderStore.saveProviderConfig(selectedProviderId.value, {
      includeApiKey,
      baseUrl: options.baseUrl,
    })
    if (!silent) {
      ElMessage.success(hadDraftApiKey ? '已保存新 Key 到账号' : '已自动保存')
    }
    await refreshStatus(selectedProviderId.value)
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    savingProviderConfig.value = false
  }
}

async function saveCurrentProviderBaseUrl() {
  if (!isAuthenticated.value || !selectedProviderId.value || currentProviderConnectionReadonly.value) {
    return
  }

  const normalizedBaseUrl = currentBaseUrlInput.value.trim()
  if (!normalizedBaseUrl) {
    return
  }

  savingProviderConfig.value = true
  try {
    await aiProviderStore.saveProviderConfig(selectedProviderId.value, {
      includeApiKey: false,
      baseUrl: normalizedBaseUrl,
    })
    setBaseUrlDraft(selectedProviderId.value, '')
    ElMessage.success('已保存地址')
    await refreshStatus(selectedProviderId.value)
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    savingProviderConfig.value = false
  }
}

async function openAddCurrentProviderBaseUrlDialog() {
  if (!isAuthenticated.value || !selectedProviderId.value || currentProviderConnectionReadonly.value) {
    return
  }

  try {
    const result = await ElMessageBox.prompt(
      '',
      `新增${currentProviderConnectionFieldLabel.value}`,
      {
        confirmButtonText: '保存',
        cancelButtonText: '取消',
        customClass: 'ai-config-compact-prompt',
        inputValue: currentBaseUrlInput.value,
        inputPlaceholder: currentProviderConnectionPlaceholder.value,
        inputValidator: (value: string) => Boolean((value || '').trim()) || `${currentProviderConnectionFieldLabel.value}不能为空`,
      },
    )
    currentBaseUrlInput.value = result.value || ''
    await saveCurrentProviderBaseUrl()
  } catch {
    return
  }
}

async function handleProviderBaseUrlChange() {
  if (currentProviderConnectionReadonly.value) {
    return
  }
  if (isAuthenticated.value) {
    await saveCurrentProviderConfig({
      includeApiKey: false,
      silent: true,
    })
    return
  }
  await refreshStatus(selectedProviderId.value)
}

async function saveCurrentProviderApiKey() {
  if (!selectedProviderId.value) {
    return
  }

  const normalizedApiKey = currentApiKeyInput.value.trim()
  if (!normalizedApiKey) {
    return
  }

  if (isAuthenticated.value) {
    await saveCurrentProviderConfig({
      includeApiKey: true,
      silent: false,
      apiKey: normalizedApiKey,
    })
    setApiKeyDraft(selectedProviderId.value, '')
    return
  }

  aiProviderStore.updateProviderConfig(selectedProviderId.value, { apiKey: normalizedApiKey })
  ElMessage.success('已保存到本地')
  await refreshStatus(selectedProviderId.value)
}

async function openAddCurrentProviderApiKeyDialog() {
  if (!selectedProviderId.value) {
    return
  }

  try {
    const result = await ElMessageBox.prompt(
      '',
      `新增${currentProviderKeyFieldLabel.value}`,
      {
        confirmButtonText: '保存',
        cancelButtonText: '取消',
        customClass: 'ai-config-compact-prompt',
        inputType: 'password',
        inputValue: currentApiKeyInput.value,
        inputPlaceholder: currentProviderKeyInputPlaceholder.value,
        inputValidator: (value: string) => Boolean((value || '').trim()) || `${currentProviderKeyFieldLabel.value}不能为空`,
      },
    )
    currentApiKeyInput.value = result.value || ''
    await saveCurrentProviderApiKey()
  } catch {
    return
  }
}

async function handleAddCurrentProviderKey() {
  if (currentProviderUsesSystemOllamaKeys.value) {
    await createOllamaAccessKeyWithPrompt()
    return
  }
  if (currentProviderUsesSystemCodexKeys.value) {
    await createCodexAccessKeyWithPrompt()
    return
  }
  await openAddCurrentProviderApiKeyDialog()
}

async function activateOllamaAccessKeyForCurrentProvider(accessKey: AiChatOllamaAccessKeySummary) {
  const providerId = selectedProviderId.value
  if (!currentProviderUsesSystemOllamaKeys.value || !isAuthenticated.value || !providerId || !accessKey.id) {
    return
  }
  if (isOllamaAccessKeyActive(accessKey)) {
    return
  }

  activatingProviderKeyId.value = accessKey.id
  try {
    const existingSavedKey = findCurrentProviderSavedKeyByMask(accessKey.masked_value)
    if (existingSavedKey) {
      await aiProviderStore.activateProviderKey(providerId, existingSavedKey.id)
      ElMessage.success('已切换访问 Key')
      await refreshStatus(providerId)
      return
    }

    const plaintext = await revealCurrentOllamaAccessKey(accessKey.id)
    if (!plaintext || selectedProviderId.value !== providerId) {
      return
    }

    aiProviderStore.updateProviderConfig(providerId, { apiKey: plaintext })
    await aiProviderStore.saveProviderConfig(providerId, { includeApiKey: true })
    setApiKeyDraft(providerId, '')
    if (selectedProviderId.value !== providerId) {
      return
    }
    const savedKey = findCurrentProviderSavedKeyByMask(accessKey.masked_value)
    if (savedKey) {
      await aiProviderStore.activateProviderKey(providerId, savedKey.id)
    }
    ElMessage.success('已切换访问 Key')
    await refreshStatus(providerId)
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    activatingProviderKeyId.value = ''
  }
}

async function activateCodexAccessKeyForCurrentProvider(accessKey: AiChatCodexAccessKeySummary) {
  const providerId = selectedProviderId.value
  if (!currentProviderUsesSystemCodexKeys.value || !isAuthenticated.value || !providerId || !accessKey.id) {
    return
  }
  if (isCodexAccessKeyActive(accessKey)) {
    return
  }

  activatingProviderKeyId.value = accessKey.id
  try {
    const existingSavedKey = findCurrentProviderSavedKeyByMask(accessKey.masked_value)
    if (existingSavedKey) {
      await aiProviderStore.activateProviderKey(providerId, existingSavedKey.id)
      ElMessage.success('已切换访问 Token')
      await refreshStatus(providerId)
      return
    }

    const plaintext = await revealCurrentCodexAccessKey(accessKey.id)
    if (!plaintext || selectedProviderId.value !== providerId) {
      return
    }

    aiProviderStore.updateProviderConfig(providerId, { apiKey: plaintext })
    await aiProviderStore.saveProviderConfig(providerId, { includeApiKey: true })
    setApiKeyDraft(providerId, '')
    if (selectedProviderId.value !== providerId) {
      return
    }
    const savedKey = findCurrentProviderSavedKeyByMask(accessKey.masked_value)
    if (savedKey) {
      await aiProviderStore.activateProviderKey(providerId, savedKey.id)
    }
    ElMessage.success('已切换访问 Token')
    await refreshStatus(providerId)
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    activatingProviderKeyId.value = ''
  }
}

async function activateCurrentSystemAccessKeyForCurrentProvider(accessKey: AiChatSystemAccessKeySummary) {
  if (currentProviderUsesSystemCodexKeys.value) {
    await activateCodexAccessKeyForCurrentProvider(accessKey as AiChatCodexAccessKeySummary)
    return
  }
  await activateOllamaAccessKeyForCurrentProvider(accessKey as AiChatOllamaAccessKeySummary)
}

async function handlePreferredModelsChange() {
  if (!selectedProviderId.value) {
    return
  }
  if (isAuthenticated.value) {
    await saveCurrentProviderConfig({
      includeApiKey: false,
      silent: true,
    })
    return
  }
  await refreshStatus(selectedProviderId.value)
}

async function updatePreferredModel(index: number, value: string) {
  if (!selectedProviderId.value) {
    return
  }

  const normalizedModelName = value.trim()
  if (!normalizedModelName) {
    ElMessage.warning('模型名不能为空')
    return
  }
  const currentModelName = (currentPreferredModels.value[index] || '').trim()
  if (normalizedModelName === currentModelName) {
    return
  }

  if (await renameKeyLevelModel(currentModelName, normalizedModelName)) {
    return
  }
  const nextModels = [...currentPreferredModels.value]
  nextModels[index] = normalizedModelName
  aiProviderStore.updateProviderConfig(selectedProviderId.value, {
    preferredModels: nextModels,
  })
  await handlePreferredModelsChange()
}

function getKeysContainingModel(modelName: string) {
  return currentProviderSavedKeys.value.filter(savedKey => savedKey.models?.includes(modelName))
}

async function saveCurrentProviderKeyModels(keyId: string, models: string[]) {
  if (!isAuthenticated.value || !selectedProviderId.value) {
    return false
  }
  const providerId = selectedProviderId.value
  savingProviderKeyId.value = keyId
  try {
    await aiProviderStore.updateProviderKeyModels(providerId, keyId, models)
    return true
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
    return false
  } finally {
    savingProviderKeyId.value = ''
  }
}

// 预设模型里属于 Key 级清单的模型，改名/删除落到对应 Key 上
async function renameKeyLevelModel(oldName: string, newName: string) {
  const savedKeys = getKeysContainingModel(oldName)
  for (const savedKey of savedKeys) {
    await saveCurrentProviderKeyModels(savedKey.id, (savedKey.models || []).map(name => (name === oldName ? newName : name)))
  }
  return savedKeys.length > 0
}

async function removeKeyLevelModel(modelName: string) {
  const savedKeys = getKeysContainingModel(modelName)
  for (const savedKey of savedKeys) {
    await saveCurrentProviderKeyModels(savedKey.id, (savedKey.models || []).filter(name => name !== modelName))
  }
  return savedKeys.length > 0
}

async function promptKeyModelName(title: string, inputValue = '') {
  try {
    const result = await ElMessageBox.prompt('', title, {
      confirmButtonText: '确定',
      cancelButtonText: '取消',
      customClass: 'ai-config-compact-prompt',
      inputValue,
      inputPlaceholder: '例如 claude-opus-5-5',
      inputValidator: (value: string) => Boolean((value || '').trim()) || '模型名不能为空',
    })
    return (result.value || '').trim()
  } catch {
    return ''
  }
}

async function addCurrentProviderKeyModel(savedKey: AiChatSavedApiKeySummary) {
  const modelName = await promptKeyModelName(`为 ${savedKey.label || savedKey.masked_value} 新增模型`)
  if (!modelName || savedKey.models?.includes(modelName)) {
    return
  }
  await saveCurrentProviderKeyModels(savedKey.id, [...(savedKey.models || []), modelName])
}

async function editCurrentProviderKeyModel(savedKey: AiChatSavedApiKeySummary, modelIndex: number) {
  const currentName = savedKey.models?.[modelIndex] || ''
  const modelName = await promptKeyModelName('修改模型', currentName)
  if (!modelName || modelName === currentName) {
    return
  }
  const nextModels = [...(savedKey.models || [])]
  nextModels[modelIndex] = modelName
  await saveCurrentProviderKeyModels(savedKey.id, nextModels)
}

async function removeCurrentProviderKeyModel(savedKey: AiChatSavedApiKeySummary, modelIndex: number) {
  await saveCurrentProviderKeyModels(savedKey.id, (savedKey.models || []).filter((_, index) => index !== modelIndex))
}

async function addPreferredModel() {
  const modelName = currentNewModelInput.value.trim()
  if (!selectedProviderId.value || !modelName) {
    return
  }

  cancelEditPreferredModel()
  aiProviderStore.updateProviderConfig(selectedProviderId.value, {
    preferredModels: [...currentPreferredModels.value, modelName],
  })
  setNewModelDraft(selectedProviderId.value, '')
  await handlePreferredModelsChange()
}

async function openAddPreferredModelDialog() {
  if (!selectedProviderId.value) {
    return
  }

  try {
    const result = await ElMessageBox.prompt('', '新增模型', {
      confirmButtonText: '新增',
      cancelButtonText: '取消',
      customClass: 'ai-config-compact-prompt',
      inputValue: currentNewModelInput.value,
      inputPlaceholder: '例如 deepseek-chat',
      inputValidator: (value: string) => Boolean((value || '').trim()) || '模型名不能为空',
    })
    currentNewModelInput.value = result.value || ''
    await addPreferredModel()
  } catch {
    return
  }
}

async function removePreferredModel(index: number) {
  if (!selectedProviderId.value) {
    return
  }
  cancelEditPreferredModel()
  if (await removeKeyLevelModel(currentPreferredModels.value[index] || '')) {
    return
  }
  aiProviderStore.updateProviderConfig(selectedProviderId.value, {
    preferredModels: currentPreferredModels.value.filter((_, itemIndex) => itemIndex !== index),
  })
  await handlePreferredModelsChange()
}

async function reorderPreferredModel(oldIndex: number, newIndex: number) {
  if (
    !selectedProviderId.value
    || oldIndex < 0
    || newIndex < 0
    || oldIndex >= currentPreferredModels.value.length
    || newIndex >= currentPreferredModels.value.length
    || oldIndex === newIndex
  ) {
    return
  }

  cancelEditPreferredModel()
  const nextModels = [...currentPreferredModels.value]
  const [movedModel] = nextModels.splice(oldIndex, 1)
  if (!movedModel) {
    return
  }
  nextModels.splice(newIndex, 0, movedModel)
  aiProviderStore.updateProviderConfig(selectedProviderId.value, {
    preferredModels: nextModels,
  })
  await handlePreferredModelsChange()
}

async function removeCurrentProviderConfig() {
  if (!isAuthenticated.value || !selectedProviderId.value) {
    return
  }

  removingProviderConfig.value = true
  try {
    await aiProviderStore.deleteProviderConfig(selectedProviderId.value)
    setBaseUrlDraft(selectedProviderId.value, '')
    setApiKeyDraft(selectedProviderId.value, '')
    clearCurrentProviderApiKeyPlaintexts()
    clearInlineEditState()
    ElMessage.success('已清除账号中的来源配置')
    await refreshStatus(selectedProviderId.value)
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    removingProviderConfig.value = false
  }
}

async function activateCurrentProviderBaseUrl(baseUrlId: string) {
  if (!isAuthenticated.value || !selectedProviderId.value) {
    return
  }
  if (currentProviderSavedBaseUrls.value.some(item => item.id === baseUrlId && item.is_active)) {
    return
  }

  activatingProviderBaseUrlId.value = baseUrlId
  try {
    await aiProviderStore.activateProviderBaseUrl(selectedProviderId.value, baseUrlId)
    ElMessage.success('已切换激活地址')
    await refreshStatus(selectedProviderId.value)
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    activatingProviderBaseUrlId.value = ''
  }
}

async function deleteCurrentProviderBaseUrl(baseUrlId: string) {
  if (!isAuthenticated.value || !selectedProviderId.value) {
    return
  }

  try {
    await ElMessageBox.confirm('将删除这个已保存的地址。', '删除地址', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }

  deletingProviderBaseUrlId.value = baseUrlId
  try {
    await aiProviderStore.deleteProviderBaseUrl(selectedProviderId.value, baseUrlId)
    cancelEditCurrentProviderBaseUrl(baseUrlId)
    ElMessage.success('已删除保存的地址')
    await refreshStatus(selectedProviderId.value)
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    deletingProviderBaseUrlId.value = ''
  }
}

async function activateCurrentProviderKey(keyId: string) {
  if (!isAuthenticated.value || !selectedProviderId.value) {
    return
  }
  if (currentProviderSavedKeys.value.some(item => item.id === keyId && item.is_active)) {
    return
  }

  activatingProviderKeyId.value = keyId
  try {
    await aiProviderStore.activateProviderKey(selectedProviderId.value, keyId)
    ElMessage.success('已切换激活 Key')
    await refreshStatus(selectedProviderId.value)
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    activatingProviderKeyId.value = ''
  }
}

async function deleteCurrentProviderKey(keyId: string) {
  if (!isAuthenticated.value || !selectedProviderId.value) {
    return
  }

  try {
    await ElMessageBox.confirm('将删除这把已保存的 API Key。', '删除 API Key', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }

  deletingProviderKeyId.value = keyId
  try {
    await aiProviderStore.deleteProviderKey(selectedProviderId.value, keyId)
    const plaintextKey = buildProviderApiKeyPlaintextKey(selectedProviderId.value, keyId)
    delete providerApiKeyPlaintexts[plaintextKey]
    delete providerApiKeyPlaintextVisible[plaintextKey]
    cancelEditCurrentProviderKey(keyId)
    ElMessage.success('已删除保存的 API Key')
    await refreshStatus(selectedProviderId.value)
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    deletingProviderKeyId.value = ''
  }
}

async function refreshStatus(providerId = selectedProviderId.value) {
  if (!providerId) {
    return
  }

  statusLoading.value = true
  status.error = ''
  const connectionPayload = aiProviderStore.buildConnectionPayload(providerId)

  try {
    const nextStatus = await fetchAiChatStatus(connectionPayload)
    await aiProviderStore.syncDiscoveredModelsFromStatus(nextStatus)
    Object.assign(status, nextStatus)
    const effectiveModels = aiProviderStore.getEffectiveModels(providerId)
    if (effectiveModels.length) {
      status.default_model = effectiveModels[0]
      status.models = effectiveModels
    }
  } catch (error) {
    const message = getErrorMessage(error)
    const providerMeta = aiProviderStore.getProviderById(providerId)
    status.provider = providerId
    status.label = providerMeta?.label || providerId || '当前来源'
    status.kind = providerMeta?.kind || 'unknown'
    status.is_custom = providerMeta?.is_custom ?? false
    status.sharing_mode = providerMeta?.sharing_mode || 'builtin'
    status.can_manage = providerMeta?.can_manage ?? false
    status.available = false
    status.configured = false
    status.supports_stream = providerMeta?.supports_stream ?? true
    status.supports_vision = providerMeta?.supports_vision ?? false
    status.requires_api_key = providerMeta?.requires_api_key ?? false
    status.base_url = connectionPayload.base_url
    status.default_model = aiProviderStore.getEffectiveModel(providerId)
    status.models = aiProviderStore.getEffectiveModels(providerId)
    status.error = message
  } finally {
    statusLoading.value = false
  }
}

function openCustomProviderDialog() {
  if (!isAuthenticated.value) {
    ElMessage.warning('登录后才能新增自定义来源')
    return
  }

  customProviderDraft.label = ''
  customProviderDraft.kind = 'openai_compatible'
  customProviderDraft.visibility = 'private'
  customProviderDraft.baseUrl = ''
  customProviderDraft.defaultModel = ''
  customProviderDialogVisible.value = true
}

async function createCustomProvider() {
  if (!isAuthenticated.value) {
    ElMessage.warning('登录后才能新增自定义来源')
    return
  }
  if (!customProviderDraft.label.trim()) {
    ElMessage.warning('请先填写自定义来源名称')
    return
  }
  if (!customProviderDraft.baseUrl.trim()) {
    ElMessage.warning(customProviderDraft.kind === 'codex_cli' ? '请先填写 Codex 命令' : '请先填写自定义来源地址')
    return
  }

  creatingCustomProvider.value = true
  try {
    const created = await aiProviderStore.createCustomProvider({
      label: customProviderDraft.label.trim(),
      kind: customProviderDraft.kind,
      visibility: customProviderDraft.visibility,
      base_url: customProviderDraft.baseUrl.trim(),
      default_model: customProviderDraft.defaultModel.trim() || undefined,
      models: [],
    })
    customProviderDialogVisible.value = false
    await aiProviderStore.loadProviders(isAuthenticated.value)
    selectedProviderId.value = created.id
    setApiKeyDraft(created.id, '')
    setNewModelDraft(created.id, '')
    await refreshStatus(created.id)
    ElMessage.success('已新增来源')
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  } finally {
    creatingCustomProvider.value = false
  }
}

async function toggleCurrentProviderDisabled() {
  const provider = currentProvider.value
  if (!provider || !canToggleCurrentProviderDisabled.value) {
    return
  }
  const disabled = !currentProviderDisabled.value
  try {
    await ElMessageBox.confirm(
      disabled
        ? `停用后 ${provider.label} 的 Key 保留，但 AI 对话、灵网、系统任务都不能再取用它，直到你在这里启用。`
        : `启用后 ${provider.label} 的 Key 会重新提供给 AI 对话、灵网和系统任务，可能产生费用。确认是你本人同意启用？`,
      disabled ? '停用来源' : '启用来源',
      { confirmButtonText: disabled ? '停用' : '启用', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  try {
    await aiProviderStore.setProviderDisabled(provider.id, disabled)
    ElMessage.success(disabled ? '已停用' : '已启用')
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  }
}

async function deleteCurrentCustomProvider() {
  if (!isAuthenticated.value || !currentProvider.value?.is_custom || !currentProviderCanManage.value) {
    return
  }

  try {
    await ElMessageBox.confirm('将删除当前自定义来源，以及它对应的账号连接配置。', '删除自定义来源', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }

  try {
    await aiProviderStore.deleteCustomProvider(currentProvider.value.id)
    await aiProviderStore.loadProviders(isAuthenticated.value)
    ensureSelectedProvider()
    await refreshStatus(selectedProviderId.value)
    ElMessage.success('已删除自定义来源')
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  }
}

async function loadHiddenProviders() {
  if (!isAuthenticated.value) {
    hiddenProviderIds.value = []
    providerOrderIds.value = []
    return
  }
  try {
    hiddenProviderIds.value = (await fetchAiChatHiddenProviders()).items
  } catch {
    hiddenProviderIds.value = []
  }
  try {
    providerOrderIds.value = (await fetchAiChatProviderOrder()).items
  } catch {
    providerOrderIds.value = []
  }
}

async function reorderProviderCard(oldIndex: number, newIndex: number) {
  const visibleIds = visibleProviders.value.map(provider => provider.id)
  const nextVisible = moveItem(visibleIds, oldIndex, newIndex)
  // 隐藏的来源保留原有排位，排在可见卡片之后
  const nextOrder = [...nextVisible, ...providerOrderIds.value.filter(id => !visibleIds.includes(id))]
  const previousOrder = providerOrderIds.value
  providerOrderIds.value = nextOrder
  try {
    providerOrderIds.value = (await saveAiChatProviderOrder(nextOrder)).items
  } catch (error) {
    providerOrderIds.value = previousOrder
    ElMessage.error(getErrorMessage(error))
  }
}

// 每个模型的渠道优先级：排过的按保存顺序，没列到的新渠道按卡片顺序追加在后面
function orderModelChannels(modelKey: string, channels: ResourceChannel[]) {
  const saved = modelChannelOrder.value[modelKey]
  if (!saved?.length) {
    return channels
  }
  const rank = new Map(saved.map((id, index) => [id, index]))
  return channels
    .map((channel, index) => ({ channel, index }))
    .sort((a, b) => (rank.get(a.channel.providerId) ?? Infinity) - (rank.get(b.channel.providerId) ?? Infinity) || a.index - b.index)
    .map(item => item.channel)
}

async function reorderModelChannels(modelKey: string, providerIds: string[]) {
  const previous = modelChannelOrder.value
  const next = { ...previous, [modelKey]: providerIds }
  modelChannelOrder.value = next
  try {
    const saved = (await saveAiChatModelChannelOrder(next)).items
    if (modelChannelOrder.value === next) {
      modelChannelOrder.value = saved
    }
  } catch (error) {
    if (modelChannelOrder.value === next) {
      modelChannelOrder.value = previous
    }
    ElMessage.error(getErrorMessage(error))
  }
}

async function loadModelChannelOrder() {
  if (!isAuthenticated.value) {
    modelChannelOrder.value = {}
    return
  }
  try {
    modelChannelOrder.value = (await fetchAiChatModelChannelOrder()).items
  } catch {
    modelChannelOrder.value = {}
  }
}

async function loadHiddenModels() {
  if (!isAuthenticated.value) {
    hiddenModelKeys.value = []
    return
  }
  try {
    hiddenModelKeys.value = (await fetchAiChatHiddenModels()).items
  } catch {
    hiddenModelKeys.value = []
  }
}

// 隐藏只影响聚合表显示：先本地即时生效，再整表保存；只采纳最后一次保存的结果
async function setResourceModelVisible(modelKey: string, visible: boolean) {
  const previous = hiddenModelKeys.value
  const next = previous.filter(key => key !== modelKey)
  if (!visible) {
    next.push(modelKey)
  }
  hiddenModelKeys.value = next
  const seq = ++hiddenModelsSaveSeq
  try {
    const saved = await saveAiChatHiddenModels(next)
    if (seq === hiddenModelsSaveSeq) {
      hiddenModelKeys.value = saved.items
    }
  } catch (error) {
    if (seq === hiddenModelsSaveSeq) {
      hiddenModelKeys.value = previous
    }
    ElMessage.error(getErrorMessage(error))
  }
}

function getProviderReferencingApps(providerId: string) {
  return aiAppStore.appDefinitions.filter(definition => {
    const config = aiAppStore.getAppConfig(definition.id)
    const appProviderId = config.provider.trim() || aiProviderStore.defaultProviderId || providers.value[0]?.id || ''
    return appProviderId === providerId
  })
}

async function afterProviderListChanged(providerId: string) {
  if (selectedProviderId.value === providerId) {
    providerOverviewActive.value = true
  }
  ensureSelectedProvider()
  if (!providerOverviewActive.value) {
    await refreshStatus(selectedProviderId.value)
  }
}

async function deleteProviderCard(providerId: string) {
  const provider = aiProviderStore.getProviderById(providerId)
  if (!isAuthenticated.value || !provider) {
    return
  }
  const deletesCustomProvider = provider.is_custom && provider.can_manage
  const referencingApps = getProviderReferencingApps(providerId)
  const lines = [
    deletesCustomProvider
      ? `将删除自定义来源「${provider.label}」，以及它保存的地址和 Key。`
      : `将清除「${provider.label}」在账号中保存的地址、Key 和模型，并从列表中隐藏（可在「已隐藏」中恢复显示）。`,
  ]
  if (referencingApps.length) {
    lines.push(`正在被以下业务引用：${referencingApps.map(item => item.label).join('、')}。`)
  }
  try {
    await ElMessageBox.confirm(lines.join(''), deletesCustomProvider ? '删除自定义来源' : '删除来源', {
      confirmButtonText: '删除',
      cancelButtonText: '取消',
      type: 'warning',
    })
  } catch {
    return
  }

  try {
    if (deletesCustomProvider) {
      await aiProviderStore.deleteCustomProvider(providerId)
      await aiProviderStore.loadProviders(isAuthenticated.value)
    } else {
      hiddenProviderIds.value = (await hideAiChatProvider(providerId)).items
      await aiProviderStore.deleteProviderConfig(providerId)
    }
    await afterProviderListChanged(providerId)
    ElMessage.success(deletesCustomProvider ? '已删除自定义来源' : '已删除并隐藏来源')
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  }
}

async function restoreHiddenProvider(providerId: string) {
  try {
    hiddenProviderIds.value = (await showAiChatProvider(providerId)).items
    if (!hiddenProviders.value.length) {
      hiddenProvidersDialogVisible.value = false
    }
  } catch (error) {
    ElMessage.error(getErrorMessage(error))
  }
}

function getErrorMessage(error: unknown) {
  if (typeof error === 'object' && error && 'response' in error) {
    const maybeError = error as {
      response?: {
        data?: {
          detail?: string
          message?: string
        }
      }
      message?: string
    }
    return maybeError.response?.data?.detail
      || maybeError.response?.data?.message
      || maybeError.message
      || '请求失败'
  }

  if (error instanceof Error) {
    return error.message
  }

  return '请求失败'
}
</script>

<style scoped>
.ai-config-page {
  min-height: 100%;
  padding: 20px;
  box-sizing: border-box;
  background: linear-gradient(180deg, #f7fafc 0%, #eef3f6 100%);
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.panel-card {
  border-radius: 8px;
  border: 1px solid rgba(203, 213, 225, 0.82);
  background: rgba(255, 255, 255, 0.94);
  box-shadow: 0 12px 30px rgba(15, 23, 42, 0.06);
}

.hero-panel {
  padding: 2px 2px 4px;
}

.eyebrow,
.panel-kicker {
  margin: 0;
  font-size: 12px;
  letter-spacing: 0;
  color: #64748b;
}

.hero-copy h1,
.panel-header h2 {
  margin: 4px 0 0;
  font-size: 22px;
  line-height: 1.15;
  color: #0f172a;
}

.workspace-grid {
  display: grid;
  grid-template-columns: minmax(260px, 320px) minmax(0, 1fr);
  gap: 14px;
  min-height: 0;
  flex: 1;
}

.provider-panel,
.editor-panel {
  min-height: 0;
  min-width: 0;
}

.panel-card {
  padding: 18px;
  height: 100%;
  box-sizing: border-box;
}

.provider-panel .panel-card {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.asset-mode-tabs {
  width: 100%;
  margin-bottom: 12px;
}

.asset-mode-tabs :deep(.el-segmented__item) {
  flex: 1;
}

.panel-header {
  display: flex;
  justify-content: space-between;
  gap: 12px;
  align-items: flex-start;
  margin-bottom: 14px;
}

.editor-header {
  justify-content: flex-end;
}

.panel-header-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 6px;
  flex-wrap: wrap;
}

.asset-add-button {
  height: 36px;
  padding: 0 16px;
  border-radius: 8px;
  font-weight: 600;
}

.provider-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}

.app-list {
  margin-top: 4px;
  padding-left: 12px;
}

.app-tree {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-height: 0;
  overflow-x: hidden;
  overflow-y: auto;
  padding-right: 2px;
}

.app-tree-group {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.app-tree-group-header {
  width: 100%;
  box-sizing: border-box;
  padding: 6px 4px;
  display: flex;
  align-items: center;
  gap: 6px;
}

.app-tree-group-toggle {
  min-width: 0;
  flex: 1;
  border: 0;
  background: transparent;
  padding: 0;
  display: flex;
  align-items: center;
  gap: 6px;
  color: #475569;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  text-align: left;
}

.app-tree-group-toggle:hover {
  color: #0f172a;
}

.app-tree-caret {
  width: 14px;
  height: 14px;
  line-height: 12px;
  text-align: center;
  color: #64748b;
  transform: rotate(0deg);
  transition: transform 0.16s ease;
}

.app-tree-caret.expanded {
  transform: rotate(90deg);
}

.app-tree-group-label {
  flex: 1;
  min-width: 0;
}

.app-tree-count {
  min-width: 20px;
  height: 18px;
  padding: 0 6px;
  border-radius: 999px;
  background: #e2e8f0;
  color: #475569;
  font-size: 12px;
  line-height: 18px;
  text-align: center;
}

.app-tree-item {
  width: 100%;
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 10px 12px;
  cursor: default;
}

.app-tree-item-button {
  min-width: 0;
  flex: 1;
  border: 0;
  background: transparent;
  padding: 0;
  text-align: left;
  cursor: pointer;
}

.app-tree-ghost {
  opacity: 0.72;
  background: #eff6ff;
}

.provider-footer {
  padding: 10px 0 4px;
  display: flex;
  justify-content: flex-start;
  align-items: center;
  gap: 8px;
}

.hidden-providers-button {
  color: #64748b;
}

.provider-card {
  position: relative;
}

.hover-delete-button {
  display: none;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: rgba(255, 255, 255, 0.92);
  color: #94a3b8;
  cursor: pointer;
}

.hover-delete-button:hover {
  color: #dc2626;
  background: #fee2e2;
}

.provider-card:hover .hover-delete-button {
  display: inline-flex;
}

.provider-delete-button {
  position: absolute;
  top: 4px;
  right: 4px;
}

/* 模型名居左、删除图标贴单元格右边缘，各行图标在同一竖线上 */
/* 极长的模型名（如 llamacpp 哈希）截断，避免撑宽整列 */
.resource-model-name {
  display: inline-block;
  vertical-align: top;
  max-width: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
}

/* 厂家名居左、齿轮贴单元格右边缘；齿轮始终保留位置只切换可见性，悬停不抖动 */
.resource-vendor-inner {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.resource-vendor-gear {
  display: inline-flex;
  flex: 0 0 auto;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  margin: -3px -6px -3px 0;
  padding: 0;
  border: 0;
  border-radius: 6px;
  background: transparent;
  color: #94a3b8;
  cursor: pointer;
  visibility: hidden;
}

.resource-vendor-gear:hover {
  color: #0e7490;
  background: #f1f5f9;
}

.resource-vendor-cell:hover .resource-vendor-gear,
.resource-vendor-cell.is-menu-open .resource-vendor-gear {
  visibility: visible;
}

.resource-model-filter {
  display: flex;
  flex-direction: column;
  max-height: 360px;
  overflow-y: auto;
}

.resource-model-filter .el-checkbox {
  height: 26px;
  margin-right: 0;
}

.hidden-provider-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.hidden-provider-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}

.provider-item {
  width: 100%;
  box-sizing: border-box;
  border: 1px solid rgba(203, 213, 225, 0.86);
  background: #fff;
  border-radius: 8px;
  padding: 12px 14px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.16s ease, box-shadow 0.16s ease, background-color 0.16s ease;
}

.provider-item:hover {
  border-color: rgba(59, 130, 246, 0.58);
  box-shadow: 0 8px 18px rgba(37, 99, 235, 0.08);
}

.provider-item.active {
  border-color: rgba(14, 116, 144, 0.66);
  box-shadow: inset 3px 0 0 rgba(14, 116, 144, 0.75);
  background: #f0f9ff;
}

.provider-item-main {
  display: flex;
  flex-direction: column;
  gap: 4px;
  flex: 1 1 auto;
  min-width: 0;
}

.provider-item-label {
  font-size: 15px;
  font-weight: 600;
  color: #0f172a;
  overflow-wrap: anywhere;
}

.provider-item-model {
  font-size: 12px;
  color: #64748b;
  word-break: break-all;
}

.provider-item-meta {
  flex: 0 0 auto;
}

.provider-overview-item {
  padding: 8px 14px;
}

.resource-panel {
  overflow-y: auto;
}

/* 宽度按内容自适应、靠左放；超出面板时渠道列再换行 */
.resource-table {
  width: auto;
  max-width: 100%;
  border-collapse: collapse;
  font-size: 13px;
  color: #334155;
}

.resource-table th,
.resource-table td {
  padding: 5px 12px;
  border: 1px solid rgba(226, 232, 240, 0.95);
  text-align: left;
  vertical-align: top;
  white-space: nowrap;
}

.resource-table td:last-child {
  white-space: normal;
}

.resource-table th {
  position: sticky;
  top: -18px;
  background: #f8fafc;
  font-weight: 600;
  color: #0f172a;
}

.resource-vendor-cell {
  font-weight: 600;
  color: #0f172a;
  background: #fbfdff;
}

.provider-item-state {
  display: inline-flex;
  align-items: center;
  padding: 3px 8px;
  border-radius: 6px;
  font-size: 12px;
  font-weight: 600;
}

.provider-item-state.is-connected {
  color: #0f766e;
  background: #ccfbf1;
}

.provider-item-state.is-ready {
  color: #15803d;
  background: #dcfce7;
}

.provider-item-state.is-pending {
  color: #92400e;
  background: #fef3c7;
}

.provider-item-state.is-neutral {
  color: #475569;
  background: #e2e8f0;
}

.settings-form :deep(.el-form-item) {
  margin-bottom: 16px;
}

.settings-form :deep(.el-form-item__label) {
  width: 100%;
}

.form-section-label {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
  color: #475569;
}

.form-section-label-main {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  min-width: 0;
}

.section-add-button {
  width: 22px;
  height: 22px;
  min-height: 22px;
  padding: 0;
  color: #2563eb;
}

.section-add-button :deep(.el-icon) {
  font-size: 15px;
}

.section-help-button {
  width: 22px;
  height: 22px;
  min-height: 22px;
  padding: 0;
  color: #64748b;
}

.section-help-button:hover,
.section-help-button:focus {
  color: #2563eb;
}

.section-check-button {
  min-height: 24px;
  padding: 0 4px;
  color: #334155;
}

.base-url-editor {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
}

.saved-base-url-section {
  margin-top: 0;
}

.saved-base-url-meta {
  flex: 1;
}

.saved-base-url-value {
  color: #475569;
  font-size: 13px;
  word-break: break-all;
}

.editable-list-value {
  min-width: 0;
  cursor: text;
}

.editable-list-value:hover {
  color: #1d4ed8;
}

.saved-inline-edit {
  flex: 1;
  min-width: min(100%, 360px);
}

.saved-key-edit-input {
  min-width: min(100%, 420px);
}

.api-key-input-row {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
  align-items: center;
  gap: 8px;
  width: 100%;
}

.api-key-secret-input {
  min-width: 0;
}

.api-key-save-button {
  min-width: 76px;
}

.app-model-row {
  display: flex;
  align-items: center;
  gap: 10px;
  width: 100%;
  flex-wrap: wrap;
}

.app-provider-select,
.app-model-select {
  width: 100%;
}

.app-model-row :deep(.el-select) {
  flex: 1;
  min-width: 220px;
}

.model-list-editor {
  display: flex;
  flex-direction: column;
  gap: 8px;
  width: 100%;
}

.model-list {
  display: flex;
  flex-direction: column;
  gap: 0;
}

.model-list-row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  padding: 7px 0;
  background: transparent;
}

.model-list-row + .model-list-row {
  border-top: 1px solid rgba(226, 232, 240, 0.9);
}

.model-list-row :deep(.el-input) {
  flex: 1;
}

.model-name-text {
  flex: 1;
  min-width: 0;
  padding: 3px 0;
  color: #334155;
  font-size: 14px;
  line-height: 24px;
  word-break: break-all;
}

.model-inline-edit {
  flex: 1;
  min-width: 0;
}

.model-list-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.row-remove-button {
  width: 22px;
  height: 22px;
  min-height: 22px;
  padding: 0;
  color: #ef4444;
}

.row-remove-button:hover,
.row-remove-button:focus {
  background: rgba(239, 68, 68, 0.08);
  color: #dc2626;
}

.row-remove-button :deep(.el-icon) {
  font-size: 14px;
}

.model-list-empty {
  padding: 10px 12px;
  border: 1px dashed rgba(203, 213, 225, 0.95);
  border-radius: 8px;
  background: #f8fafc;
  color: #64748b;
  font-size: 13px;
}

.account-config-row {
  display: flex;
  justify-content: flex-end;
  margin-top: 6px;
}

.saved-key-section {
  margin-top: 6px;
  display: flex;
  flex-direction: column;
  gap: 0;
  width: 100%;
}

.saved-key-list {
  display: flex;
  flex-direction: column;
  gap: 0;
  width: 100%;
}

.saved-key-item {
  border: 0;
  border-radius: 0;
  background: transparent;
  padding: 7px 0;
  width: 100%;
  box-sizing: border-box;
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.saved-key-item + .saved-key-item {
  border-top: 1px solid rgba(226, 232, 240, 0.9);
}

.saved-choice-item {
  cursor: pointer;
  transition: background-color 0.16s ease;
}

.saved-choice-item:hover {
  background: #f8fafc;
}

.saved-choice-item:focus-visible {
  outline: 2px solid rgba(37, 99, 235, 0.42);
  outline-offset: 2px;
}

.saved-choice-item.active {
  background: transparent;
}

.saved-choice-item.active .saved-key-label {
  color: #1d4ed8;
}

.saved-choice-radio {
  flex: 0 0 auto;
  width: 15px;
  height: 15px;
  margin: 0;
  cursor: pointer;
  accent-color: #2563eb;
}

.saved-choice-radio:disabled {
  cursor: default;
}

.saved-key-meta {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
  min-width: 0;
}

.saved-key-label {
  font-weight: 600;
  color: #0f172a;
}

.saved-key-models {
  flex-basis: 100%;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px;
  min-width: 0;
}

.saved-key-model-chip {
  display: inline-flex;
  align-items: center;
  gap: 2px;
  font-size: 12px;
  color: #334155;
  padding: 0 2px 0 6px;
  border-radius: 6px;
  background: #f1f5f9;
  line-height: 20px;
}

.saved-key-model-remove {
  border: 0;
  background: transparent;
  color: #94a3b8;
  cursor: pointer;
  padding: 0 3px;
  font-size: 13px;
  line-height: 1;
}

.saved-key-model-remove:hover {
  color: #dc2626;
}

.saved-key-models-empty {
  font-size: 12px;
  color: #94a3b8;
}

.saved-key-model-add.el-button {
  height: 20px;
  padding: 0 4px;
}

.saved-key-mask {
  font-family: Consolas, 'Courier New', monospace;
  font-size: 12px;
  color: #475569;
  padding: 2px 5px;
  border-radius: 6px;
  background: #f8fafc;
  word-break: break-all;
}

.saved-key-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-left: auto;
}

.saved-key-eye-button {
  color: #64748b;
  padding: 0 4px;
}

.key-help-content {
  display: flex;
  flex-direction: column;
  gap: 8px;
  color: #475569;
  font-size: 13px;
  line-height: 1.55;
}

.key-help-content p {
  margin: 0;
}

.key-help-title {
  color: #0f172a;
  font-weight: 600;
}

.status-alert {
  margin-top: 4px;
}

:global(.ai-config-compact-prompt .el-message-box__message) {
  display: none;
}

:global(.ai-config-compact-prompt .el-message-box__input) {
  padding-top: 0;
}

:global(.ai-config-key-help-popover) {
  padding: 12px;
}

@media (max-width: 980px) {
  .workspace-grid {
    grid-template-columns: 1fr;
  }
}

@media (max-width: 640px) {
  .ai-config-page {
    padding: 16px;
  }

  .hero-panel {
    padding: 0;
  }

  .panel-card {
    border-radius: 8px;
  }

  .panel-card {
    padding: 14px;
  }

  .api-key-input-row {
    grid-template-columns: 1fr;
  }

  .api-key-save-button {
    width: 100%;
  }

  .model-list-row {
    flex-wrap: wrap;
  }
}
</style>
