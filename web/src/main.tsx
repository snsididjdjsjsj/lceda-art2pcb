import React, { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import '@fontsource-variable/inter';
import '@fontsource-variable/jetbrains-mono';
import '@fontsource/noto-sans-sc/400.css';
import '@fontsource/noto-sans-sc/500.css';
import '@fontsource/noto-sans-sc/700.css';
import '@xyflow/react/dist/style.css';
import './index.css';
import { Toaster } from 'sonner';
import App from './App';

class StudioErrorBoundary extends React.Component<
  { children: React.ReactNode },
  { error: Error | null }
> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <div className="flex h-screen w-screen flex-col items-center justify-center bg-[#121214] p-6 text-[#F2F2F5]">
          <div className="max-w-lg rounded-lg border border-[#34343B] bg-[#1A1A1E] p-6">
            <h1 className="text-base font-medium text-rose-400">LCEDA-Art2PCB Studio 渲染异常</h1>
            <pre className="mt-3 overflow-auto rounded bg-[#121214] p-3 font-mono text-xs text-rose-300">
              {this.state.error.message}
            </pre>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="mt-4 cursor-pointer rounded-md bg-[#F2F2F5] px-4 py-2 text-sm font-medium text-[#121214]"
            >
              重新加载
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <StudioErrorBoundary>
      <App />
      <Toaster
        position="bottom-center"
        theme="dark"
        toastOptions={{
          style: {
            background: '#1E1E22',
            border: '1px solid #323239',
            color: '#F2F2F5',
            fontSize: '13px',
          },
        }}
      />
    </StudioErrorBoundary>
  </StrictMode>
);
