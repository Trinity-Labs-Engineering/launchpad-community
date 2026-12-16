import { useEffect, useState } from 'react';
import { fetchStorageReport } from './api';
import { formatFileSize } from './fileSize';
import type { StorageCategory, StorageVolume } from './types';

const STORAGE_LABELS: Record<string, string> = {
  'Song recordings': 'Recordings',
  'Update bundles': 'Updates',
  'Other user files': 'Other Files',
  'Transfer drive reservation': 'USB',
  'Artemis app data': 'App Data',
  'System data': 'System',
  'Settings and cache': 'Settings',
  'Other protected data': 'Other',
};

export function storageCategoryPresentation(item: StorageCategory) {
  return {
    label: STORAGE_LABELS[item.label] ?? item.label,
    color: item.label === 'Transfer drive reservation' ? 'var(--launchpad-blue)'
      : item.label === 'Artemis app data' ? '#ef4444' : item.color,
  };
}

export function StorageSummary() {
  const [volume, setVolume] = useState<StorageVolume | 'unavailable' | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    void fetchStorageReport(AbortSignal.any([controller.signal, AbortSignal.timeout(5000)]))
      .then(report => {
        const volume = report.dataPartition;
        if (controller.signal.aborted) return;
        setVolume(volume?.total > 0 && volume.used + volume.available > 0 ? volume : 'unavailable');
      })
      .catch(() => {
        if (!controller.signal.aborted) setVolume('unavailable');
      });
    return () => controller.abort();
  }, []);

  if (!volume || volume === 'unavailable') {
    return <span className="storage-tile-summary" id="storage-tile-summary">
      <span role="status">{volume === 'unavailable' ? 'Storage Unavailable' : 'Summary Loading'}</span>
    </span>;
  }

  const usedShare = volume.used / (volume.used + volume.available);
  const categories = volume.used > 0 ? volume.categories.filter(item => item.size > 0) : [];
  const categorized = categories.reduce((sum, item) => sum + item.size, 0);
  if (categorized < volume.used) {
    categories.push({ label: 'Unlisted', size: volume.used - categorized, color: '#94a3b8' });
  }
  const categoryTotal = Math.max(categorized, volume.used);
  const legend = categories.map(item => ({ ...storageCategoryPresentation(item), size: item.size, sourceLabel: item.label }));

  return (
    <span className="storage-tile-summary" id="storage-tile-summary">
      <span className="storage-tile-totals">
        <span>{formatFileSize(volume.used)} Used</span>
        <span>{formatFileSize(volume.available)} Free</span>
      </span>
      <span className="storage-tile-bar" aria-hidden="true">
        {legend.map(item => (
          <span key={item.sourceLabel} style={{ background: item.color, width: `${100 * usedShare * (item.size / categoryTotal)}%` }} />
        ))}
      </span>
      <span className="storage-tile-legend">
        {legend.map(item => (
          <span key={item.sourceLabel} className="storage-tile-category">
            <span className="storage-tile-swatch" style={{ background: item.color }} aria-hidden="true" />
            {item.label} <span>{formatFileSize(item.size)}</span>
          </span>
        ))}
      </span>
    </span>
  );
}
