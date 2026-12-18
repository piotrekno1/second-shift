import { apiGet } from './api'
import type { User } from '../types'

export function fetchUser(): Promise<User> {
  return apiGet<User>('/me')
}
