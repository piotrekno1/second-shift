import { defineQueryOptions } from '@pinia/colada'

import { api, data } from '../services/api'

export const overviewQuery = defineQueryOptions({
  key: ['overview'],
  query: () => data(api.GET('/api/overview')),
})

export const repositoriesQuery = defineQueryOptions({
  key: ['repositories'],
  query: () => data(api.GET('/api/repositories')),
})
