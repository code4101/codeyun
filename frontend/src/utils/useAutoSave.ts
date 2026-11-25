import { computed, onBeforeUnmount, ref } from 'vue';
import { createAutoSave, type AutoSaveOptions, type AutoSaveStatus } from './autoSave.ts';

export type { AutoSaveDraftCandidate, AutoSaveStatus } from './autoSave.ts';

export const useAutoSave = <T>(options: AutoSaveOptions<T>) => {
  const saveStatus = ref<AutoSaveStatus>('saved');
  const lastDraftAt = ref<number | null>(null);
  const { start, dispose, hasUnsavedChanges, ...actions } = createAutoSave(options, {
    statusChanged: status => { saveStatus.value = status; },
    draftTimeChanged: timestamp => { lastDraftAt.value = timestamp; }
  });
  start();
  onBeforeUnmount(() => dispose());

  return {
    ...actions,
    saveStatus,
    lastDraftAt,
    hasUnsavedChanges: computed(() => {
      // The snapshot data lives in the shared controller. Status invalidates this computed value.
      void saveStatus.value;
      return hasUnsavedChanges();
    })
  };
};
