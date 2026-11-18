<template>
  <div class="smart-time-input">
    <el-input
      v-model="displayValue"
      :placeholder="placeholder"
      :size="size"
      :style="inputStyle"
      :disabled="disabled"
      @blur="handleCommit"
      @keydown.enter="handleCommit"
    />
    <el-tooltip effect="light" placement="top">
      <template #content>
        <div style="line-height: 1.6; max-width: 200px;">
          <b>快捷时间输入:</b><br/>
          支持简写格式，自动补全:<br/>
          - <b>14</b> &rarr; 14:00:00<br/>
          - <b>1430</b> &rarr; 14:30:00<br/>
          - <b>143015</b> &rarr; 14:30:15<br/>
          - <b>930</b> &rarr; 09:30:00<br/>
          (输入回车或焦点离开生效)
        </div>
      </template>
      <el-icon class="help-icon"><QuestionFilled /></el-icon>
    </el-tooltip>
  </div>
</template>

<script setup lang="ts">
import { ref, watch } from 'vue';
import { expandSmartTime } from '@/utils/smartTime';
import { QuestionFilled } from '@element-plus/icons-vue';

const props = defineProps({
  modelValue: {
    type: String,
    default: ''
  },
  placeholder: {
    type: String,
    default: '时间'
  },
  size: {
    type: String as any,
    default: 'small'
  },
  inputStyle: {
    type: [Object, String],
    default: () => ({ width: '100px' })
  },
  disabled: {
    type: Boolean,
    default: false
  }
});

const emit = defineEmits(['update:modelValue', 'change']);

const displayValue = ref(props.modelValue);

watch(() => props.modelValue, (val) => {
  displayValue.value = val;
});

const handleCommit = () => {
  const val = displayValue.value;
  if (!val) {
      // Allow empty? If so, emit empty.
      // But typically we want a valid time. 
      // If empty, let's just emit empty and let parent handle it.
      emit('update:modelValue', '');
      emit('change', '');
      return;
  }

  const expanded = expandSmartTime(val);
  if (expanded) {
    displayValue.value = expanded;
    emit('update:modelValue', expanded);
    emit('change', expanded);
  } else {
    // If invalid, revert to prop value (reset)
    displayValue.value = props.modelValue;
  }
};

</script>

<style scoped>
.smart-time-input {
    display: inline-flex;
    align-items: center;
}
.help-icon {
    margin-left: 5px;
    font-size: 14px;
    color: #909399;
    cursor: help;
}
</style>
