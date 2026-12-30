import { createApp } from 'vue';
import App from './App.vue';
import './styles/base.css';
import { applyInitialPreferences } from './app/ui';

// Apply saved theme, language and font scale before the first paint to avoid a flash.
applyInitialPreferences();

createApp(App).mount('#app');
