<script setup lang="ts">
import Shared from '../../../../../lingnet/lingnet/web/workbench/WorkbenchPane.vue'
// A script-only SFC re-export receives an empty render function from Vite.
// Render the shared component explicitly and forward every slot.
defineOptions({ inheritAttrs: false })
</script>
<template>
  <Shared v-bind="$attrs">
    <template v-for="(_, name) in $slots" #[name]="slotProps">
      <slot :name="name" v-bind="slotProps || {}" />
    </template>
  </Shared>
</template>
