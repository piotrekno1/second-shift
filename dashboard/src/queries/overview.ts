import { defineQueryOptions } from '@pinia/colada'

import { api, data } from '../services/api'
import { Root } from './changes'

export const overviewQuery = defineQueryOptions({
  key: [Root.overview],
  query: () => data(api.GET('/api/overview')),
})
