import { initialiseLanguage } from '../../../i18n';

void initialiseLanguage().then(() => import('./main'));
