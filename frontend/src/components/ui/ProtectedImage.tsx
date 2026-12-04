import React, { useEffect, useState } from 'react';
import { fetchProtectedBlobUrl, resolveSignedMediaUrl } from '../../lib/api';

interface ProtectedImageProps extends React.ImgHTMLAttributes<HTMLImageElement> {
  srcPath?: string | null;
  fallback?: React.ReactNode;
}

export function ProtectedImage({ srcPath, fallback = null, alt, ...imgProps }: ProtectedImageProps) {
  const [resolvedSrc, setResolvedSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    let objectUrlToRevoke: string | null = null;
    setFailed(false);
    setResolvedSrc(null);

    if (!srcPath) return;

    const load = async () => {
      if (srcPath.startsWith('/api/cameras/') || (srcPath.startsWith('/api/') && !srcPath.startsWith('/api/media/'))) {
        const blobUrl = await fetchProtectedBlobUrl(srcPath);
        if (!active) {
          if (blobUrl) URL.revokeObjectURL(blobUrl);
          return;
        }
        objectUrlToRevoke = blobUrl;
        setResolvedSrc(blobUrl);
      } else {
        const signed = await resolveSignedMediaUrl(srcPath);
        if (active) {
          setResolvedSrc(signed);
        }
      }
    };

    load();
    return () => {
      active = false;
      if (objectUrlToRevoke) {
        URL.revokeObjectURL(objectUrlToRevoke);
      }
    };
  }, [srcPath]);

  if (!srcPath || failed || !resolvedSrc) {
    return <>{fallback}</>;
  }

  return (
    <img
      {...imgProps}
      src={resolvedSrc}
      alt={alt || ''}
      onError={(e) => {
        setFailed(true);
        imgProps.onError?.(e);
      }}
    />
  );
}
