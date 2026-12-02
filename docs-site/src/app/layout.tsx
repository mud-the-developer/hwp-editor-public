import './global.css';
import type { Metadata } from 'next';
import type { ReactNode } from 'react';
import { Provider } from '@/components/provider';

export const metadata: Metadata = {
  title: {
    template: '%s | HWP Editor 문서',
    default: 'HWP Editor 문서: Windows에서 HWPX와 HWP5 미리보기',
  },
  description:
    'Windows 설치 키트의 체크섬 확인, 작업 폴더의 HWPX와 읽기 전용 HWP5 미리보기, 저장 이력 비교 및 OMP 사용법',
};

export default function Layout({ children }: { children: ReactNode }) {
  return (
    <html lang="ko" suppressHydrationWarning>
      <body className="flex min-h-screen flex-col antialiased">
        <Provider>{children}</Provider>
      </body>
    </html>
  );
}
